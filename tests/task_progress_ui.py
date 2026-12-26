"""Real shell, task routes and temporary filing jobs. No external agent or court connections."""
import os
import time
import threading
import json
from fastapi import HTTPException
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
from tests.codex_tasks_ui import FRONT, Server, server_for
from tests.test_workbuddy_tasks import DRAFT, HandoffTests


def check(browser, engine, agent):
    fixture = HandoffTests()
    fixture.setUp()
    session = fixture.app
    mock = Server()
    page = browser.new_page(viewport={"width":1440,"height":900}, service_workers="block", reduced_motion="reduce" if engine=="chromium" else "no-preference")
    page.set_default_timeout(8500)
    page.add_init_script("if (window===top) localStorage.setItem('stella.welcome.dismissed.v1','1')")
    errors, forbidden = [], []
    page.on("pageerror",lambda e: errors.append(str(e)))
    live = page.frame_locator(".tab-page.active > iframe.tab-iframe")
    center = page.frame_locator("iframe.workbuddy-frame")
    el = center.locator
    def shot(label):
        if os.getenv("STELLA_UI_CAPTURE"):
            page.screenshot(path=str(Path(os.environ['STELLA_UI_CAPTURE'])/f"{engine}-{agent}-{label}.png"))

    try:
        folder = fixture.filing_source()["folder"]
        if agent == "workbuddy":
            from tests.test_workbuddy_tasks import connector_judgment
            connector_judgment(Path(folder)/"附民事判决书.pdf", 12)
        (Path(folder)/"申请书.docx").rename(Path(folder)/("强制执行申请书.docx" if agent=="workbuddy" else "民事起诉状.docx"))
        if agent=="codex":
            sub=Path(folder)/"随附材料"
            sub.mkdir()
            (Path(folder)/"证明.docx").rename(sub/"证明.docx")
            (sub/"业务审批表_示例.docx").write_bytes(b"internal")
        fixture.enterContext(patch.dict(os.environ,CODEX_HOME=str(session.runtime)))
        (session.runtime/"models_cache.json").write_text(json.dumps(dict(models=[
            dict(slug="test-model",display_name="Preview",visibility="list",supported_reasoning_levels=[])])))
        session.action.return_value = {"id":9,"title":DRAFT["title"],"open_in_stella":"/case-manager?case_id=9"}
        with patch("backend.codex_tasks.AppServer",return_value=mock), patch("backend.codex_tasks.executable",return_value="fixture"), \
             patch("backend.workbuddy_connector._open_workbuddy") as launch, session.client, server_for(session):
            origin = session.origin
            session.enable(case_materials=True,create_case=True)
            if agent=="codex":
                assert session.client.put("/api/codex/settings",headers={"Origin":origin,"X-Stella-Tasks":"1"},
                                          json={"case_materials":True,"create_case":True}).is_success
                page.add_init_script("if (window===top) localStorage.setItem('stella.taskAgent','codex')")

            def route_local(route):
                req = route.request
                if not req.url.startswith(origin+"/"):
                    return route.abort()
                path = urlsplit(req.url).path
                if path.startswith("/static/"):
                    asset = (FRONT/path[8:]).resolve()
                    if FRONT in asset.parents and asset.is_file():
                        return route.fulfill(path=asset)
                    return route.abort()
                if path in ("/","/case-manager","/workbuddy-manager","/automation-filing"):
                    return route.fulfill(path=FRONT/((path[1:] or "index")+".html"))
                if path=="/api/automated-filing/folder/select":
                    return route.fulfill(json={"folder_path":folder})
                if path=="/api/automated-filing/folders":
                    return route.continue_()
                if path=="/api/ai-task-center" or path.startswith(("/api/codex/","/api/workbuddy/")):
                    return route.continue_()
                if path.startswith("/api/automated-filing/jobs") and req.method=="GET":
                    return route.continue_()
                if (path.startswith(("/api/automated-filing/","/api/case-manager/court-online/")) and req.method!="GET"
                        or "/intake/recognize" in path):
                    forbidden.append(path)
                    return route.abort()
                if path=="/api/case-manager/cases" and "case_id=9" in req.url:
                    return route.fulfill(json=dict(DRAFT,id=9,case_kind="ordinary",client_profiles=[],audit_logs=[]))
                if path.endswith("/session-status"):
                    return route.fulfill(json=dict(server_reachable=True,authenticated=True))
                if path=="/api/case-manager/offline-snapshot":
                    return route.fulfill(json=dict(cases={"active":[],"archived":[]},todos=[],hearings=[],preservations=[],appeals=[]))
                if path in ("/api/domains","/api/authors","/api/tag-categories"):
                    return route.fulfill(json=[])
                return route.fulfill(json=dict(items=[],total=0,groups=[],conversations=[]))
            page.route("**/*",route_local)
            page.goto(origin+"/?native-shell=1")
            page.wait_for_function("typeof appStartupComplete!=='undefined'&&appStartupComplete")
            page.evaluate("openCaseManagerTab({initialTab:'cases'})")
            page.wait_for_function("""()=>typeof document.querySelector('.tab-page.active iframe')?.contentWindow.openNewCaseDetail==='function' &&
                typeof document.querySelector('.tab-page.active iframe')?.contentWindow.caseIntakeHtml==='function'""")
            live.locator("body").evaluate("()=>openNewCaseDetail()")
            live.locator(".case-manual-start button").click()
            original = page.frame_locator("iframe[src^='/case-manager?']").first.locator("#case-detail-clients [data-client-name]")
            original.fill("未保存的委托人")
            first_models = threading.Event()
            original_call = mock.call
            def delayed_models(method, params, *args, **kwargs):
                if method=="model/list":
                    assert first_models.wait(6)
                return original_call(method,params,*args,**kwargs)
            with patch.object(mock,"call",side_effect=delayed_models):
                try:
                    page.locator("#workbuddy-task-btn").click()
                    if agent=="codex":
                        el('#cx-models button[aria-label="选择模型"]').click(timeout=3000)
                        el('#cx-models .cx-option').filter(has_text="Preview").wait_for(timeout=1800)
                finally:
                    first_models.set()
                if agent=="codex":
                    el('#cx-models .cx-option').filter(has_text="test-model").wait_for()
                    page.keyboard.press("Escape")
            el('.wb-nav a[href="#wb-quick-title"]').click()
            el("#wb-request").wait_for()
            assert el("body").get_attribute("data-agent")==agent
            assert center.get_by_role("button", name="语音输入").count() == 0
            assert el("#wb-request").evaluate("e => Math.abs(e.offsetWidth - e.parentElement.clientWidth) <= 1")
            def send(gate=None, expected=2):
                start=time.monotonic()
                el("#wb-send").click()
                if gate:
                    try:
                        live.locator("#aiProgressStage").filter(has_text="正在准备立案材料").wait_for(timeout=3000)
                        assert live.locator("#materialCount").inner_text()==("3 份" if execution else "2 份")
                        print(engine,agent,"pending filing visible before server release",round(time.monotonic()-start,3),flush=True)
                        shot("preparing")
                    finally:
                        gate.set()
                live.locator(".task-native").wait_for()
                if agent=="codex":
                    assert mock.responses.get(timeout=4)["success"]
                    return mock.key
                live.get_by_text("等待 WorkBuddy 领取",exact=True).first.wait_for()
                key = launch.call_args.args[1]
                manifest=fixture.read(key)
                assert len(manifest["workspace_files"])==expected and manifest["next_page"] is None
                return key
            def step(key, tool, **arguments):
                if agent=="codex":
                    mock.tool(tool,task_id=key,**arguments)
                else:
                    r=session.call(tool,dict(task_id=key,**arguments))
                    assert r.is_success,r.text[:200]
            def accepted():
                if agent=="codex":
                    data=mock.responses.get(timeout=4)
                    assert data["success"],data
            el('[data-wb-start="create_case"]').click()
            el("#wb-files").set_input_files([dict(name=n,mimeType="text/plain",buffer=b"test") for n in ("模拟起诉状.txt","模拟合同.txt")])
            key=send()
            live.locator(".task-files").filter(has_text="已提供 2 / 2").wait_for()
            assert original.input_value()=="未保存的委托人"
            assert page.evaluate("id=>!JSON.stringify(tabState.tabs).includes(id)", key)
            assert not any(key in f.url for f in page.frames)
            if agent=="codex":
                mock.emit("item/agentMessage/delta",itemId="1",delta="正在核对两个主体 <em>仅文本</em>")
                live.locator(".task-updates").filter(has_text="正在核对两个主体").wait_for()
                assert not live.locator(".task-updates em").count()
            shot("reading")
            page.set_viewport_size({"width":390,"height":820})
            page.emulate_media(color_scheme="dark")
            assert live.locator(".task-native").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            page.wait_for_timeout(450)
            shot("mobile")
            page.set_viewport_size({"width":1440,"height":900})
            page.emulate_media(color_scheme="light")
            live.locator("#caseIntakeProgress").filter(has_text="已提供整份材料").wait_for()
            sample=dict(DRAFT,current_stage="一审",memo="测试备注",parties=[
                dict(name="甲公司",role="原告",party_type="单位",identity_code="示例代码",address="示例地址"),
                dict(name="乙某",role="被告",party_type="个人"),
                dict(name="丙公司",role="第三人",party_type="单位")],
                case_numbers=[dict(DRAFT["case_numbers"][0],handler_contact="匿名承办人"),dict(case_no="（2099）示例2号",court="示例机构")])
            step(key,"stella_submit_task",case_draft=sample)
            accepted()
            if agent=="codex":
                mock.complete()
            def choice(key):
                return live.locator('[data-intake-choice="'+key+'"]')
            choice("party-0-client").wait_for()
            assert live.locator("#confirmCaseTask").is_disabled()
            assert live.locator(".case-intake-result-count strong").inner_text()=="0"
            if agent=="workbuddy":
                choice("number-1-no").click()
                choice("party-0-client").click()
                assert choice("number-1-no").get_attribute("aria-pressed")=="true"
                choice("number-1-yes").click()
            else:
                choice("party-0-client").click()
            assert live.locator(".case-intake-result-count strong").inner_text()=="10"
            title_box=live.locator("#intakeCaseTitle")
            assert title_box.input_value()=="甲公司与乙某、丙公司买卖合同纠纷"
            assert not live.locator(".case-intake-results select").count()
            assert live.locator("[data-intake-records] h3").inner_text()=="识别记录"
            for k in ("party-1-other","party-2-other","number-1-yes","question-0-yes","question-4-yes"):
                assert choice(k).get_attribute("aria-pressed")=="true",k
            assert not live.locator("#caseIntakeProgress").is_visible()
            live.locator("#drawerBody").evaluate("e=>e.scrollTop=0")
            shot("review")
            nav=live.locator("#caseIntakeNav")
            header=live.locator(".case-intake-results-header")
            y=header.bounding_box()["y"]
            for label in ("请求事项","联系人","案号"):
                nav.get_by_role("button",name=label,exact=True).click()
                nav.locator('[aria-current="location"]').filter(has_text=label).wait_for(timeout=3000)
                assert header.bounding_box()["y"]==y
            shot("numbers")
            live.locator("#drawerBody").evaluate("e=>e.scrollTo({top:0,behavior:'instant'})")
            nav.locator('[aria-current="location"]').filter(has_text="案件材料").wait_for(timeout=3000)
            page.set_viewport_size({"width":390,"height":820})
            page.emulate_media(color_scheme="dark")
            page.wait_for_timeout(400)
            assert live.locator(".case-intake-question").evaluate_all("els=>els.every(e=>e.scrollWidth<=e.clientWidth+1)")
            assert nav.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            shot("review-mobile")
            page.set_viewport_size({"width":1440,"height":900})
            page.emulate_media(color_scheme="light")
            choice("party-0-skip").click()
            assert choice("question-3-no").get_attribute("aria-pressed")=="true"
            assert live.locator("#confirmCaseTask").is_disabled()
            choice("unassigned").click()
            assert live.locator("#confirmCaseTask").is_enabled()
            live.get_by_placeholder("姓名或单位",exact=True).fill("补填客户")
            assert choice("unassigned").get_attribute("aria-pressed")=="false"
            live.get_by_placeholder("姓名或单位",exact=True).fill("")
            choice("party-0-client").click()
            assert choice("question-3-yes").get_attribute("aria-pressed")=="true"
            choice("number-1-no").click()
            choice("question-2-no").click()
            choice("party-1-skip").click()
            choice("party-2-client").click()
            live.get_by_label("当事人名称",exact=True).first.fill("")
            live.get_by_label("当事人名称",exact=True).first.fill("甲公司更名")
            assert title_box.input_value()=="甲公司更名、丙公司买卖合同纠纷"
            title_box.fill("核对后的案名")
            choice("type-2-3").click()
            assert choice("type-2-3").get_attribute("aria-pressed")=="true"
            choice("type-2-0").click()
            assert title_box.input_value()=="核对后的案名"
            live.locator(".intake-extra summary").first.click()
            live.get_by_label("证件号码",exact=True).first.fill("证件修正")
            live.get_by_role("textbox",name="请求正文").fill("支付价款（修订）")
            live.locator("#drawerBody").evaluate("e=>e.scrollTop=0")
            assert choice("number-1-no").get_attribute("aria-pressed")=="true"
            assert choice("question-2-no").get_attribute("aria-pressed")=="true"
            session.action.assert_not_called()
            live.get_by_text("返回本次任务").click()
            el("#wb-detail").get_by_text("在新建案件中查看").click()
            assert choice("party-0-client").get_attribute("aria-pressed")=="true"
            assert choice("party-2-client").get_attribute("aria-pressed")=="true"
            assert choice("party-1-skip").get_attribute("aria-pressed")=="true"
            assert page.locator("iframe[src^='/case-manager?']").count()==2
            live.get_by_text("确认建案",exact=True).click()
            live.locator("#drawerTitle").filter(has_text=DRAFT["title"]).wait_for()
            session.action.assert_called_once()
            saved=session.action.call_args.args[1]
            assert saved["title"]=="核对后的案名"
            assert [(p["name"],p["party_group"]) for p in saved["parties"]]==[("甲公司更名","client"),("丙公司","client")]
            assert saved["parties"][0]["identity_code"]=="证件修正"
            assert len(saved["case_numbers"])==1 and saved["case_numbers"][0]["handler_contact"]=="匿名承办人"
            assert saved["contacts"][0]["category"]=="client"
            assert saved["claims"][0]["claim_text"]=="支付价款（修订）"
            assert not saved.get("memo")
            assert original.input_value()=="未保存的委托人"
            page.locator("#workbuddy-task-btn").click()
            el('[data-wb-start="filing"]').click()
            execution=agent=="workbuddy"
            primary=el("#wb-options .btn-primary")
            assert primary.inner_text()=="选择本地文件夹"
            assert primary.evaluate("e=>e===document.activeElement")
            assert el("#wb-options button").all_text_contents()==["选择本地文件夹","从案件选择","添加参考材料"]
            assert all(el(selector).is_hidden() for selector in ("#wb-toolbar","#wb-request","#wb-after-compose","#wb-grid"))
            assert el("#wb-filing-steps [aria-current]").inner_text().endswith("选择材料")
            shot("filing-start")
            page.evaluate("setThemeMode('dark')")
            page.set_viewport_size({"width":390,"height":844})
            page.wait_for_timeout(400)  # Wait for the shell navigation to fold.
            assert el("#wb-compose").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            assert primary.is_visible() and el("#wb-relate").is_visible() and el("#wb-attach").is_visible()
            shot("filing-start-narrow")
            page.set_viewport_size({"width":1440,"height":900})
            page.evaluate("setThemeMode('light')")
            el("#wb-relate").click()
            el("#wb-case-search").press("Escape")
            assert el("#wb-relate").evaluate("e=>e===document.activeElement")
            el("#wb-filing-back").click()
            assert el("#wb-request").is_visible() and el("#wb-toolbar #wb-relate").is_visible()
            el('[data-wb-start="filing"]').click()
            el("#wb-options button").filter(has_text="选择本地文件夹").click()
            el(".wb-file-list label").last.wait_for()
            assert el("#wb-filing-steps [aria-current]").inner_text().endswith("确认并发送")
            assert el("#wb-options [aria-pressed=true]").inner_text()=="自动识别"
            assert el("#wb-guidance").is_visible() and el("#wb-request").is_hidden()
            el("#wb-options").get_by_text("取消全选",exact=True).click()
            assert el("#wb-send").is_disabled()
            el("#wb-options").get_by_text("全选",exact=True).click()
            assert el("#wb-send").is_enabled()
            shot("filing-review")
            el("#wb-filing-more").click()
            assert el("#wb-request").is_visible() and el("#wb-templates").is_visible()
            el("#wb-request").fill("核对当事人名称")
            el("#wb-filing-more").click()
            assert el("#wb-request").is_hidden()
            assert "一并发送" in el("#wb-filing-more").inner_text()
            el("#wb-filing-more").click()
            assert el("#wb-request").input_value()=="核对当事人名称"
            el("#wb-request").fill("")
            el("#wb-filing-more").click()
            if agent=="codex":
                el(".wb-filing-scope summary").filter(has_text="共 3 个文件").click()
                assert folder in el(".wb-filing-scope").inner_text()
                assert "随附材料　2 个" in el(".wb-filing-scope").inner_text()
                assert "律所内部审批表" in el("#wb-options").inner_text()
                for n in range(55):
                    (sub/f"新增证据{n}.pdf").write_bytes(b"not selected")
                el("#wb-options").get_by_text("重新扫描",exact=True).click()
                el(".wb-filing-scope summary").filter(has_text="共 58 个文件").wait_for()
                el(".wb-file-list button").filter(has_text="显示更多").click()
                assert el(".wb-file-list label").count()==57
                assert el(".wb-file-list input:checked").count()==2
                el(".wb-filing-scope summary").click()
                shot("selection")
            with patch("backend.workbuddy_filing.prepare",side_effect=HTTPException(409,"模拟准备失败")):
                el("#wb-send").click()
                live.locator("#aiProgressField").filter(has_text="模拟准备失败").wait_for()
                live.get_by_text("返回任务中心",exact=True).click()
                el(".wb-file-list label").last.wait_for()
                assert el(".wb-file-list input[type=checkbox]:checked").count()==(3 if execution else 2)
            from backend.workbuddy_filing import prepare
            gate=threading.Event()
            def slow_prepare(*args,**kwargs):
                assert gate.wait(6)
                return prepare(*args,**kwargs)
            with patch("backend.workbuddy_filing.prepare",side_effect=slow_prepare):
                key=send(gate)
            live.locator(".task-files").filter(has_text="已提供 2 / 2").wait_for()
            if execution:
                live.locator(".task-files summary").filter(has_text="仅作附件 1 份").wait_for(timeout=3000)
                live.locator("#timeline").filter(has_text="未将正文或页图交给 AI").wait_for(timeout=3000)
            assert live.locator("#filingExecution" if execution else "#filingCivil").get_attribute("aria-pressed")=="true"
            assert not live.locator("#chooseFolderBtn").is_visible()
            assert "任务已完成，请在任务中心查看" not in page.locator("body").inner_text()
            live.locator("#timeline").filter(has_text="已提供 · ").wait_for()
            shot("filing")
            page.set_viewport_size({"width":780,"height":840})
            assert live.locator(".task-native").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            page.set_viewport_size({"width":1440,"height":900})
            facts={"case_name":"测试争议","court_name":"示例法院","request" if execution else "lawsuit_request":"匿名请求",
                   "applicants" if execution else "plaintiffs":[dict(name="甲公司",identity_type="legal_entity")],
                   "respondents" if execution else "defendants":[dict(name="乙公司",identity_type="legal_entity")]}
            if not execution:
                facts.update(cause="买卖合同纠纷",facts_reason="示例事实")
            cats=["execution_application","enforcement_basis"] if execution else ["complaint","evidence"]
            draft=dict(facts=facts,materials=[dict(file_id=i,category=cat,selected=True) for i,cat in enumerate(cats,1)])
            draft["review_notes"]=["材料版本需选择", "材料版本需选择", ""]
            if agent=="codex":
                assert "新增证据" not in str(mock.params["input"])
                mock.emit("item/agentMessage/delta",itemId="note",delta="暂未收到交回回执。")
                mock.complete()
                live.locator("#aiProgressStage").filter(has_text="未收到可核对").wait_for()
                assert not live.locator(".ai-progress-track").is_visible()
                shot("retry")
                live.get_by_text("返回本次任务",exact=True).click()
                el(".cx-action").get_by_text("重新交回草稿",exact=True).wait_for()
                assert "材料调阅还剩" in el("#wb-detail").locator("xpath=..").inner_text()
                el("#wb-detail").get_by_text("在自动化立案中查看").click()
                mock.hold_reply=True
                before=mock.turn
                live.get_by_text("重新交回草稿",exact=True).click()
                live.locator("#aiProgressStage").filter(has_text="正在重新交回").wait_for()
                assert mock.turn==before+1
                mock.hold_reply=False
            step(key,"stella_submit_task",filing_draft=draft)
            if agent=="codex":
                accepted()
                mock.complete()
                live.locator(".cx-preview").filter(has_text="匿名请求").wait_for()
                assert "保存到本机" in live.locator("#aiProgressStage").inner_text()
                assert "不会写入一张网" in live.locator(".cx-decision").inner_text()
                assert "如果拒绝" in live.locator(".cx-decision").inner_text()
                assert not session.client.get("/api/automated-filing/jobs?filing_kind=civil").json()["jobs"]
                shot("approval")
                assert not live.locator(".task-updates").is_visible()
                live.get_by_text("返回本次任务",exact=True).click()
                el("#wb-detail").get_by_role("button",name="确认保存本地草稿").wait_for()
                assert "待核对草稿" in el("#wb-detail .workbuddy-access-head strong").inner_text()
                assert not el("#wb-detail textarea").first.is_visible()
                shot("center-review")
                el("#wb-detail").get_by_text("在自动化立案中查看").click()
                live.get_by_role("button",name="确认保存本地草稿").click()
            field=live.locator("#execRequest" if execution else "#request")
            live.locator("#step2[aria-current=step]").wait_for()
            # The review step can already be active while the native animation is filling fields.
            live.locator("#aiProgress").wait_for(state="hidden",timeout=12000)
            assert field.input_value()=="匿名请求"
            assert live.locator("#review").text_content().count("材料版本需选择")==1
            assert live.locator('[data-material="0"]').first.is_checked()
            assert page.evaluate("()=>tabState.tabs.find(t=>t.id===tabState.activeTabId).data.jobId > 0")
            field.fill("保留我的修改")
            shot("filled")
            page.locator("#workbuddy-task-btn").click()
            el('[data-wb-start="create_case"]').click()
            el("#wb-files").set_input_files(dict(name="取消测试.txt",mimeType="text/plain",buffer=b"example"))
            send(expected=1)
            live.locator(".task-controls").get_by_text("取消任务",exact=True).click()
            live.get_by_text("确认取消任务",exact=True).click()
            live.locator("#caseIntakeProgress").filter(has_text="任务已取消").wait_for()
            assert not live.locator(".task-files").is_visible()
            session.action.assert_called_once()
            assert not errors,errors
            assert not forbidden,forbidden
            fixture.no_ai.assert_not_called()
            print(engine,agent,"native intake, resume and confirm, filing review and local fill passed",flush=True)
    except Exception:
        print(errors, forbidden, live.locator("body").inner_text(timeout=1500)[:700],flush=True)
        shot("failure")
        raise
    finally:
        page.close()
        fixture.doCleanups()


if __name__=="__main__":
    assert os.getenv("STELLA_RUN_BROWSER_TESTS")=="1"
    with sync_playwright() as pw:
        for engine in (("chromium",) if os.getenv("STELLA_CHROMIUM_ONLY") else ("chromium","webkit")):
            executable=os.getenv("STELLA_TEST_BROWSER_PATH") if engine=="webkit" else None
            if executable:
                assert Path(executable).resolve().name=="pw_run.sh"
            with getattr(pw,engine).launch(headless=True,executable_path=executable) as browser:
                for agent in ("workbuddy","codex"):
                    check(browser,engine,agent)
