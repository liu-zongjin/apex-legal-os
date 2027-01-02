"""Task-center checks using fictional records and an isolated loopback FastAPI app."""
import json
import os
import socket
import threading
import time
import subprocess
import sys
from contextlib import contextmanager
import uvicorn
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from tests.test_codex_tasks import Server
from tests.test_workbuddy_connector import WorkBuddyConnectorTests

FRONT = Path(__file__).resolve().parents[1] / "frontend"


@contextmanager
def server_for(session):
    # WebKit omits file bytes from intercepted multipart post_data_buffer. Use real uploads.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        session.origin = "http://127.0.0.1:" + str(sock.getsockname()[1])
        session.client.base_url = session.origin
        server = uvicorn.Server(uvicorn.Config(session.client.app, proxy_headers=False, lifespan="off", log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets":[sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.02)
            assert server.started
            yield
        finally:
            server.should_exit = True
            thread.join(4)


def desktop_search(session):
    entry = FRONT.parent / "backend" / "codex_history_stdio.py"
    path = session.runtime / "data" / "codex-connector" / "desktop.json"
    message = dict(jsonrpc="2.0", id=1, method="tools/call", params={"name":"stella_search_results","arguments":{}})
    run = subprocess.run([sys.executable,"-I","-B",str(entry),str(path)], text=True, check=True,
                         input=json.dumps(message)+"\n", capture_output=True, timeout=12)
    result = json.loads(run.stdout)["result"]
    assert not result.get("isError"),result
    return json.loads(result["content"][0]["text"])["items"]


def check(browser, session, mock, engine):
    page = browser.new_page(viewport={"width":1440, "height":900}, device_scale_factor=2, service_workers="block", reduced_motion="reduce")
    errors = []
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.add_init_script("if (window === top) localStorage.setItem('stella.welcome.dismissed.v1','1')")
    page.set_default_timeout(6500)
    origin = session.origin
    recent = {}
    checkpoint = {}

    def route_handler(route):
        req = route.request
        if not req.url.startswith(origin + "/"):
            return route.abort()
        path = urlsplit(req.url).path
        if path.startswith("/static/"):
            asset = (FRONT / path[8:]).resolve()
            if FRONT in asset.parents and asset.is_file():
                return route.fulfill(path=asset)
            return route.abort()
        if path in ("/","/workbuddy-manager","/case-manager"):
            return route.fulfill(path=FRONT/((path[1:] or 'index') + '.html'))
        if path == "/api/case-manager/case-lookup":
            return route.fulfill(json={"items":[{"id":1,"title":"测试合同案件","current_stage":"一审"}]})
        if path == "/api/codex/tasks/case-review":
            rows = [dict(key="review-key",decision="确认存在反证",date="",statement="模拟已付款项",
                         note="检查原文",sources=[dict(file_id=1,locator="第2页")])] if req.post_data_json.get("with_reviews") else []
            return route.fulfill(json={"review_id":"fixture","recipient":"Codex","summary":"授权调阅 1 份原件","names":["答辩状.docx"],"reviewed":rows})
        if path == "/api/codex/tasks/case-scope":
            return route.fulfill(json={"binding":"fixture","access":"agent_read_v1"})
        if path == "/api/case-manager/cases/1/local-files/list":
            return route.fulfill(json={"items":[{"path":"答辩状.docx","name":"答辩状.docx","ai_supported":True}]})
        if req.method == "GET" and path in recent:
            if req.headers.get("x-stella-recent") == "1":
                return route.fulfill(json=recent[path])
            if req.headers.get("x-stella-history") == "1":
                return route.fulfill(json={"items":recent[path]["items"]})
        if path.endswith("/tasks/history") and path[:-8] in recent:
            entries = [item for item in recent[path[:-8]]["past"] if item.get("archived")]
            return route.fulfill(json={"items":entries,"next_offset":None})
        if checkpoint and path in ("/api/codex/tasks/details", "/api/codex/tasks/saved"):
            if req.post_data_json.get("id")==checkpoint["id"]:
                if path.endswith("/details"):
                    assert req.post_data_json.get("past")
                    return route.fulfill(json={"steps":[]})
                return route.fulfill(json=checkpoint)
        if path == "/api/ai-task-center" or path.startswith(("/api/codex/", "/api/workbuddy/")):
            if path == "/api/workbuddy/open":
                return route.fulfill(json={"opened":True})
            return route.continue_()
        if path in ("/api/domains","/api/authors","/api/tag-categories"):
            return route.fulfill(json=[])
        if path.endswith("/session-status"):
            return route.fulfill(json={"server_reachable":True,"authenticated":True})
        return route.fulfill(json={"items":[],"total":0,"conversations":[],"groups":[]})

    page.route("**/*",route_handler)
    frame = page.frame_locator("iframe.workbuddy-frame")
    el = frame.locator
    entry = page.locator("#workbuddy-task-btn")

    def shot(label):
        if os.getenv("STELLA_UI_CAPTURE"):
            page.screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"])/f"{engine}-{label}.png"))

    def brand(label, connected):
        page.locator('#workbuddy-task-btn[aria-label="' + label + '"]').wait_for()
        assert entry.inner_text() == label
        assert page.evaluate("StellaTaskCenter.connected") == connected
        logos = connected or ["workbuddy", "codex", "kimi", "harness"]
        assert entry.locator("[data-ai-marks] svg").is_hidden()
        assert page.locator("#workbuddy-card img:not([hidden])").evaluate_all("els=>els.map(e=>e.dataset.logo)") == logos
        if os.getenv("STELLA_UI_CAPTURE"):
            entry.screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"])/f"{engine}-tab-{label}.png"))
        assert entry.locator("img:visible").evaluate_all("els=>els.map(e=>e.dataset.logo)") == logos
        page.wait_for_function("Array.from(document.querySelectorAll('#workbuddy-task-btn img')).every(i=>i.naturalWidth>0)")
        # Masked logos have different transparent margins and CSS scales. Compare their layout slots.
        slots = entry.locator("img:visible").evaluate_all("els=>els.map(e=>[e.offsetLeft,e.offsetWidth,e.offsetTop])")
        for a,b in zip(slots,slots[1:]):
            assert a[2]==b[2] and a[1]>0 and 0 <= b[0]-a[0]-a[1] <= 2, (logos, slots)
        assert page.locator("iframe.workbuddy-frame").count()==1

    def heading(agent):
        other = "codex" if agent == "workbuddy" else "workbuddy"
        names = {"codex":"Codex 任务中心","workbuddy":"WorkBuddy 任务中心"}
        el(f'h1 .ai-marks:not(.ai-dual) [data-logo="{agent}"]').wait_for()
        assert el('h1').inner_text() == names[agent]
        assert el('h1 img').count() == 1 and el('.ai-switch img').count() == 3
        alternate = el(f'.ai-switch[data-agent="{other}"]')
        assert alternate.inner_text() == names[other].split()[0]
        assert alternate.locator('img').get_attribute("data-logo") == other
        assert alternate.get_attribute("aria-label") == "切换至 " + names[other]
        kimi = el('.ai-switch[data-agent="kimi"]')
        assert kimi.inner_text() == 'Kimi' and kimi.get_attribute('data-connected') == 'false'
        assert kimi.locator('img').get_attribute("data-logo") == 'kimi'
        harness = el('.ai-switch[data-agent="harness"]')
        assert harness.inner_text() == 'DeepSeek Harness' and harness.get_attribute('data-connected') == 'false'
        assert harness.locator('img').get_attribute("data-logo") == 'harness'
        title = el('h1').bounding_box()
        bubble = alternate.bounding_box()
        assert 0 < bubble['x'] - title['x'] - title['width'] <= 20
        assert abs(title['y']+title['height']/2 - bubble['y']-bubble['height']/2)<3
        if os.getenv("STELLA_UI_CAPTURE"):
            el('.apex-settings-title-row').screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"])/f"{engine}-{agent}.png"))

    def choose(box, name, value):
        el(box + ' button[aria-label="' + name + '"]').click()
        if os.getenv("STELLA_UI_CAPTURE") and name == "选择思考强度":
            el(box + ' .cx-options').screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"])/f"{engine}-effort.png"))
        el(box + ' .cx-option').filter(has_text=value).click()

    def sizes(prefix):
        for width in (320,390,768,1024,1440):
            page.set_viewport_size({"width":width, "height":850})
            assert el("body").evaluate("()=>document.documentElement.scrollWidth<=innerWidth+1"), (prefix,width)
            if prefix.startswith("draft"):
                prompt=el("#wb-request").bounding_box()
                heading=el(".pl-heading").bounding_box()
                for control in ("#cx-models","#wb-send"):
                    rect=el(".wb-request-line "+control).bounding_box()
                    gap=rect["y"]-prompt["y"]-prompt["height"]
                    assert 0<=gap<(20 if width==1440 else 130) and rect["y"]+rect["height"]<heading["y"], (width,control,rect)
                assert abs(el("#cx-models").bounding_box()["y"]-el("#wb-send").bounding_box()["y"])<5
            if prefix == "approval":
                el(".cx-action").evaluate("e=>e.scrollIntoView({block:'center'})")
            if prefix == "default-models":
                el("#wb-defaults").evaluate("e=>e.scrollIntoView({block:'start'})")
            if width in (390,1440):
                shot(prefix+str(width))
    try:
        page.goto(origin + "/?native-shell=1")
        page.wait_for_function("typeof appStartupComplete!=='undefined'&&appStartupComplete")
        entry.click()
        el("#ai-welcome").wait_for()
        brand("AI扩展任务中心",[])
        # All other combinations are exercised by the connection flow below.
        for logos in (["kimi"], ["workbuddy","kimi"], ["codex","kimi"], ["workbuddy","codex","kimi"],
                      ["harness"], ["workbuddy","codex","kimi","harness"]):
            page.evaluate("ids => StellaTaskCenter.update({workbuddy:ids.includes('workbuddy'),codex:ids.includes('codex'),kimi:ids.includes('kimi'),harness:ids.includes('harness')})", logos)
            brand(("DeepSeek Harness 任务中心" if logos == ["harness"] else "Kimi 任务中心") if len(logos)==1 else "AI 扩展任务中心",logos)
        page.evaluate("() => StellaTaskCenter.refresh()")
        brand("AI扩展任务中心",[])
        assert el(".ai-switch:visible").count() == 0
        assert el('#ai-welcome [data-setup=kimi]').is_visible()
        assert el('#ai-welcome [data-setup=harness]').is_visible()
        sizes("welcome")
        el('[data-wb-start="add_todo"]').click()
        el("#ai-welcome h2").filter(has_text="记一条待办").wait_for()
        # Simulate an independent window connecting Kimi after this iframe loaded.
        page.evaluate("StellaTaskCenter.update({workbuddy:false,codex:false,kimi:true})")
        if page.evaluate("StellaTaskCenter.codexQuickConnect"):
            el('[data-setup="codex"]').filter(has_text="一键连接 Codex").click()
            el("#wb-request").wait_for()
            brand("Codex 任务中心", ["codex"])
            assert "turn/start" not in mock.calls
            el('.wb-nav a[href="#workbuddy-access-title"]').click()
            assert not el('[data-workbuddy-scope][aria-checked=true]').count()
        else:
            el('[data-setup="codex"]').click()
            el("#cx-check").wait_for()
            brand("Kimi 任务中心", ["kimi"])
            page.evaluate("() => StellaTaskCenter.refresh()")
            brand("AI扩展任务中心", [])
            el("#cx-check").click()
            el("#cx-status").filter(has_text="已通过").wait_for()
            sizes("connect")
            el("#cx-access").click()
        el('#wb-grant-everything').click()
        el("#wb-request").wait_for()
        brand("Codex 任务中心",["codex"])
        heading("codex")
        assert el("#cx-models").is_hidden() and el("#wb-send").is_disabled()
        shot("guide-todo")
        el("#wb-filing-more").click()
        # A stalled refresh must not hide the existing choices.
        gate = threading.Event()
        original_call = mock.call
        def slow_list(method, params, *args, **kwargs):
            if method == "model/list":
                assert gate.wait(6)
            return original_call(method, params, *args, **kwargs)
        with patch.object(mock,"call",side_effect=slow_list):
            try:
                el('#cx-models button[aria-label="选择模型"]').click()
                el('#cx-models .cx-option').filter(has_text="test-model").wait_for(timeout=1800)
            finally:
                gate.set()
            page.keyboard.press("Escape")
            page.wait_for_timeout(150)
        # Both menus read the current App Server catalog without reopening the task center.
        original_call = mock.call
        def changed_catalog(method, params, *args, **kwargs):
            if method == "model/list":
                return {"data":[{"model":"fresh","displayName":"Fresh","defaultReasoningEffort":"low",
                                 "supportedReasoningEfforts":[{"reasoningEffort":"low"},{"reasoningEffort":"high"}]}]}
            return original_call(method,params,*args,**kwargs)
        with patch.object(mock,"call",side_effect=changed_catalog):
            choose("#cx-models","选择模型","Fresh")
            choose("#cx-models","选择思考强度","高")
        choose("#cx-models","选择模型","test-model")
        choose("#cx-models","选择思考强度","高")
        assert "思考强度 · 高" in el("#cx-models").inner_text()
        if os.getenv("STELLA_UI_CAPTURE"):
            el(".wb-send-group").screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"])/f"{engine}-send.png"))
        sizes("compose")
        el("#wb-ask").filter(has_text="记一条待办").wait_for()
        el("#wb-request").fill("请新增一条核对材料的待办")
        el('.ai-switch[data-agent=workbuddy]').click()
        el('#workbuddy-connect').click()
        el('#wb-grant-everything').click()
        el("#wb-request").wait_for()
        brand("AI 扩展任务中心",["workbuddy","codex"])
        assert el("#wb-request").input_value()=="请新增一条核对材料的待办"
        heading("workbuddy")
        assert el("#cx-models").is_hidden()
        assert not el('h1 .ai-marks').evaluate("e=>e.getAnimations().length")
        el('.wb-nav a[href="#wb-quick-title"]').click()
        el('#workbuddy-activity-message').filter(has_text='还没有任务').wait_for(state='attached')
        assert el("#wb-grid").is_hidden()
        page.emulate_media(reduced_motion="no-preference")
        for width in (1440,1280,1024,920,850,768,600,390,320):
            page.set_viewport_size({"width":width,"height":850})
            page.locator("iframe.workbuddy-frame").evaluate("""async el => {
                el.getBoundingClientRect();
                const transitions = document.getAnimations().filter(a=>a instanceof CSSTransition);
                await Promise.allSettled(transitions.map(a=>a.finished));
            }""")
            frames = el("body").evaluate("""async body => {
                const wait = () => new Promise(resolve => requestAnimationFrame(resolve));
                const samples = [];
                const selectors = ['.workbuddy-page-header','.wb-tools','#wb-toolbar','#wb-guidance',
                    '.wb-enhanced > header','#wb-grid','.workbuddy-activity','.wb-nav','#wb-compose'];
                const sample = () => {
                    const {top,height} = document.querySelector('.workbuddy-panel').getBoundingClientRect();
                    const row = [body.dataset.agent,top,height,...selectors.map(q=>document.querySelector(q)?.getBoundingClientRect().height)];
                    if (JSON.stringify(row)!==JSON.stringify(samples.at(-1))) samples.push(row);
                };
                await wait(); await wait(); sample();
                for (const next of ['codex','workbuddy']) {
                    document.querySelector('.ai-switch[data-agent='+next+']').click();
                    const timeout = performance.now() + 5000;
                    while (body.dataset.agent !== next && performance.now() < timeout) { await wait(); sample(); }
                    if (body.dataset.agent !== next) throw new Error('Did not switch to ' + next);
                    const end = performance.now() + 550;
                    while (performance.now() < end) { await wait(); sample(); }
                }
                return samples;
            }""")
            assert {row[0] for row in frames} == {"workbuddy","codex"}
            assert len(set((row[1],row[2]) for row in frames)) == 1, (engine, width, frames)
        print(engine, "stable task card at nine window widths", flush=True)
        page.set_viewport_size({"width":1440,"height":850})
        el('.ai-switch[data-agent=codex]').click()
        el('h1 [data-logo=codex]').wait_for()
        assert el('h1 .ai-marks').evaluate("e=>e.getAnimations().length")
        el('h1 .ai-marks').evaluate("e=>Promise.all(e.getAnimations().map(a=>a.finished)).then(()=>true)")
        heading("codex")
        page.emulate_media(reduced_motion="reduce")
        assert "思考强度 · 高" in el("#cx-models").inner_text()
        execution = el("#cx-mode")
        assert execution.inner_text() == "原生模式"
        def choose_mode(label):
            execution.click()
            el(".cx-mode-picker .cx-option").filter(has_text=label).click()
            assert execution.inner_text() == label
        execution.click()
        assert "任务目录外" in el(".cx-mode-picker [aria-pressed=true]").inner_text()
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Escape")
        assert execution.evaluate("e=>e===document.activeElement") and execution.inner_text()=="原生模式"
        choose_mode("隔离模式")
        assert el("#wb-public").is_hidden()
        choose_mode("完全访问")
        el("#wb-send").click()
        dialog = el("#cx-confirm-full")
        dialog.wait_for()
        assert dialog.locator("#cx-full-task").inner_text().strip()
        original_size = page.viewport_size
        for width, height in [(1440, 850), (320, 560), (710, 220)]:
            page.set_viewport_size({"width": width, "height": height})
            assert dialog.evaluate("""e => {
                const r = e.getBoundingClientRect();
                return Math.abs(r.left + r.width/2 - innerWidth/2) <= 1 &&
                       Math.abs(r.top + r.height/2 - innerHeight/2) <= 1 &&
                       e.scrollWidth <= e.clientWidth + 1 && r.height < innerHeight &&
                       document.activeElement === e.querySelector('[value=cancel]');
            }"""), (engine, width, height)
        page.set_viewport_size(original_size)
        before_cancel = el("#wb-request").input_value()
        page.keyboard.press("Escape")
        el("#wb-prepare-status").filter(has_text="未确认完全访问").wait_for()
        assert not mock.turn and el("#wb-request").input_value() == before_cancel
        el("#wb-send").click()
        el("#cx-confirm-full button[value=cancel]").click()
        el("#wb-prepare-status").filter(has_text="未确认完全访问").wait_for()
        assert not mock.turn
        choose_mode("原生模式")
        assert el("#wb-public").is_visible()
        el("#wb-keep").click()
        el("#wb-draft-panel button").filter(has_text="本机 7 天").click()
        el("#wb-send").filter(has_text="交给 Codex").click()
        el(".cx-chat").wait_for()
        assert "原生模式" in el(".cx-phase").inner_text()
        # Wait for the first task read before injecting an event into its thread.
        assert mock.responses.get(timeout=3)["success"]
        el(".cx-reply textarea").fill("保留未发送的补充要求")
        mock.emit("item/commandExecution/requestApproval","anon",command="python -V",cwd="fixture",
                  reason="检查可用工具 <b>示例</b>", proposedExecpolicyAmendment=["python"])
        card = el(".cx-action")
        card.filter(has_text="查看技术详情").wait_for()
        assert "查看本机安装的版本" in card.inner_text() and "可能的风险" in card.inner_text()
        assert "如果拒绝" in card.inner_text() and "检查可用工具 <b>示例</b>" in card.inner_text()
        assert "proposedExecpolicyAmendment" not in card.inner_text() and card.locator("pre").is_hidden()
        assert card.locator(".cx-command").inner_text() == "python -V"
        assert not card.locator("b").count()
        for width in (320, 768, 1440):
            page.set_viewport_size({"width":width,"height":800})
            assert card.evaluate("e=>e.scrollWidth<=e.clientWidth+1"), width
            if os.getenv("STELLA_UI_CAPTURE") and width in (320,1440):
                card.screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"])/f"{engine}-request-{width}.png"),scale="css")
        page.set_viewport_size(original_size)
        card.locator("summary").click()
        assert "python -V" in card.inner_text()
        card.locator("summary").click()
        assert el(".cx-reply textarea").is_hidden()
        el(".cx-action button").filter(has_text="拒绝").click()
        el(".cx-action .cx-preview").wait_for(state="hidden")
        assert el(".cx-reply textarea").input_value()=="保留未发送的补充要求"
        el(".wb-fullscreen").click()
        el("#wb-detail.wb-focus").wait_for()
        page.keyboard.press("Escape")
        el("#wb-detail.wb-focus").wait_for(state="detached")
        assert mock.responses.get(timeout=2)=={"decision":"decline"}
        mock.emit("item/commandExecution/requestApproval","net",networkApprovalContext={"host":"example.invalid","protocol":"https"})
        card.get_by_text("允许这次联网？",exact=True).wait_for()
        assert "example.invalid" in card.inner_text() and "对方可能收到" in card.inner_text()
        assert "连接会被阻止" in card.inner_text() and card.locator("pre").is_hidden()
        card.get_by_role("button",name="拒绝").click()
        assert mock.responses.get(timeout=2)=={"decision":"decline"}
        assert mock.model=="test-model" and mock.params["effort"]=="high"
        assert "请新增一条核对材料的待办" in el(".cx-lines .cx-user").inner_text()
        el(".cx-elapsed").filter(has_text="秒").wait_for()
        mock.emit("item/started",item={"id":"s","type":"agentMessage","phase":"commentary"})
        mock.emit("item/agentMessage/delta",itemId="s",delta="## 进展\n\n正在**核对日期**")
        el(".cx-lines").filter(has_text="正在核对日期").wait_for()
        el(".cx-chat textarea").fill("明天九点")
        mock.emit("item/agentMessage/delta",itemId="s",delta="和案号")
        el(".cx-lines").filter(has_text="和案号").wait_for()
        assert el(".cx-chat textarea").input_value()=="明天九点"
        assert el(".cx-chat textarea").evaluate("e=>document.activeElement===e")
        assert el(".cx-lines .cx-codex h2").inner_text() == "进展"
        assert el(".cx-lines .cx-codex strong").inner_text() == "核对日期"
        assert not el(".cx-lines .wb-result-tools").count()
        for i in range(3):
            item = dict(type="commandExecution",id=str(i),command="hidden-command")
            mock.emit("item/started",item=item)
            if i != 2:
                mock.emit("item/completed",item=dict(item,status="completed",durationMs=123))
        bucket = el(".cx-tool-summary").filter(has_text="3 次")
        bucket.wait_for()
        assert bucket.get_attribute("aria-expanded")=="false"
        assert "hidden-command" not in el(".cx-lines").text_content()
        def check_thread_width():
            assert el("#wb-detail").evaluate("""d => {
                const {left,right} = d.getBoundingClientRect();
                return ['.cx-lines','.cx-reply','.cx-codex'].every(s => {
                    const box = d.querySelector(s).getBoundingClientRect();
                    return box.left >= left && box.left - left <= 24 && box.right <= right && right - box.right <= 24;
                });
            }""")
        check_thread_width()
        el("#wb-detail").evaluate("e=>e.scrollIntoView({block:'center'})")
        shot("conversation")
        bucket.click()
        mock.emit("item/completed",item=dict(item,status="failed",durationMs=2700))
        el(".cx-status li").filter(has_text="失败 · 2.7 秒").wait_for()
        assert bucket.get_attribute("aria-expanded")=="true"
        assert el(".cx-status li:visible").count()==3
        el(".wb-fullscreen").click()
        check_thread_width()
        shot("thread")
        mock.emit("item/agentMessage/delta",itemId="long",delta="\n\n".join("核对日期 %d"%i for i in range(60)))
        lines = el(".cx-lines")
        lines.filter(has_text="核对日期 59").wait_for()
        assert lines.evaluate("e=>e.scrollHeight-e.clientHeight-e.scrollTop < 3")
        lines.evaluate("e=>e.scrollTop=0")
        el(".cx-jump").wait_for()
        mock.emit("item/agentMessage/delta",itemId="long",delta="\n\n记录已更新")
        lines.filter(has_text="记录已更新").wait_for()
        assert lines.evaluate("e=>e.scrollTop===0")
        el(".cx-jump").click()
        assert lines.evaluate("e=>e.scrollHeight-e.clientHeight-e.scrollTop < 3")
        page.keyboard.press("Escape")
        assert el(".cx-chat textarea").input_value()=="明天九点"
        el('.cx-chat input[type=file]').set_input_files({"name":"补充.txt","mimeType":"text/plain","buffer":b"demo"})
        el('.cx-chat .wb-chips').filter(has_text="补充.txt").wait_for()
        el('#wb-detail button').filter(has_text="补充要求").click()
        el(".cx-lines").filter(has_text="明天九点").wait_for()
        mock.tool("stella_read_task", task_id=mock.key, page=2)
        added = mock.responses.get(timeout=2)
        assert added["success"]
        files = json.loads(added["contentItems"][0]["text"])["workspace_files"]
        assert (Path(mock.start_params["cwd"])/files[-1]["workspace_file"]).read_bytes() == b"demo"
        mock.tool("stella_create_todo",request_id=mock.key,title="核对材料",remind_at="2099-01-01 09:00")
        el(".cx-action .cx-preview").wait_for()
        assert "提醒时间" in el(".cx-action .cx-preview").inner_text()
        assert not session.action.called
        sizes("approval")
        # Background approvals reopen the right agent after the task tab closed.
        el('.ai-switch[data-agent="workbuddy"]').click()
        el('#wb-send').filter(has_text="交给 WorkBuddy").wait_for()
        page.evaluate("closeTab(tabState.activeTabId)")
        page.locator("iframe.workbuddy-frame").wait_for(state="detached")
        # Native command and local write may both have raised an approval notification.
        notice = page.locator("#system-messages-dialog .stella-message").filter(has_text="Codex 任务等待审批").first
        notice.wait_for(state="attached", timeout=9500)
        page.locator("#system-messages-btn").click()
        notice.locator("summary").click()
        notice.get_by_role("button").click()
        heading("codex")
        el('#wb-journal .wb-row-action').filter(has_text="查看审批").wait_for()
        el('.wb-nav a[href="#wb-quick-title"]').click()
        el('[data-preview="recent"]').click()
        el("#wb-preview").filter(has_text="测试文章").wait_for()
        el('[data-preview="recent"]').click()
        assert el("#wb-preview").is_hidden()
        assert el('[data-preview="recent"]').get_attribute("aria-expanded") == "false"
        for width in (320,390,768,960,1440):
            page.set_viewport_size({"width":width,"height":850})
            el("#wb-ask").evaluate("e=>e.scrollIntoView({block:'start'})")
            assert el("#wb-task-home").evaluate("e=>e.scrollWidth<=e.clientWidth+1"), width
            assert el("#wb-attach").bounding_box()["y"] == el("#wb-public").bounding_box()["y"], width
            if os.getenv("STELLA_UI_CAPTURE"):
                el("#wb-task-home").screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"])/f"{engine}-home-{width}.png"), scale="css")
            execution.click()
            if os.getenv("STELLA_UI_CAPTURE") and width in (320,1440):
                el(".cx-mode-picker .cx-options").screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"])/f"{engine}-mode-{width}.png"), scale="css")
            assert el(".cx-mode-picker .cx-options").evaluate("e=>e.getBoundingClientRect().right<=innerWidth+1"), width
            page.keyboard.press("Escape")
        el("#cx-models").filter(has_text="思考强度 · 高").wait_for()
        el('.wb-task-row').filter(has_text="等待审批").click()
        assert "不会添加待办" in el(".cx-action").inner_text()
        el(".cx-action button").filter(has_text="添加待办").click()
        el(".cx-action .cx-preview").wait_for(state="hidden")
        assert mock.responses.get(timeout=2)["success"] and session.action.call_count==1
        mock.complete()
        el("#wb-detail button").filter(has_text="继续对话").wait_for()
        assert el(".cx-elapsed").is_hidden()
        with patch.object(mock,"call",side_effect=changed_catalog):
            choose("#wb-detail .cx-pickers","选择模型","Fresh")
        choose("#wb-detail .cx-pickers","选择模型","Small")
        assert "思考强度 · 高" in el("#cx-models").inner_text()
        assert "思考强度 · 低" in el("#wb-detail .cx-pickers").inner_text()
        el(".cx-chat textarea").fill("继续")
        el(".cx-chat textarea").press("Shift+Enter")
        assert el(".cx-chat textarea").input_value()=="继续\n"
        el(".cx-chat textarea").press("Enter")
        el(".cx-lines").filter(has_text="收到补充问题").wait_for()
        assert mock.params["model"]=="small" and mock.params["effort"]=="low"
        answer = el(".cx-codex").filter(has_text="收到补充问题")
        assert not answer.get_by_text("导出 MD").is_visible()
        answer.get_by_text("导出与更多").press("Enter")
        answer.get_by_text("导出 MD").wait_for()
        answer.get_by_text("导出 Word").click()
        el("#ask-word-export-modal [data-layout=court_document]").wait_for()
        el("#ask-word-export-modal .ask-word-export-cancel").click()
        page.emulate_media(color_scheme="dark")
        sizes("chat-dark")
        el("#wb-defaults").click()
        todo = el("[data-default-model=add_todo]")
        todo.click()
        el("#wb-grid .cx-option").filter(has_text="Small").click()
        todo.filter(has_text="Small").wait_for()
        sizes("default-models")
        el("#wb-defaults").click()
        el('[data-wb-start="add_todo"]').click()
        el("#wb-filing-more").click()
        assert "Small" in el("#cx-models").inner_text() and "思考强度 · 低" in el("#cx-models").inner_text()
        choose("#cx-models","选择模型","test-model")
        el("#wb-filing-back").click()
        assert "思考强度 · 高" in el("#cx-models").inner_text()
        el('[data-wb-start="add_todo"]').click()
        el('#wb-request').fill("准备停止")
        choose_mode("完全访问")
        el('#wb-send').click()
        el("#cx-confirm-full button[value=allow]").click()
        # Keep Playwright's route callbacks running through both confirmation and task creation.
        el(".cx-phase").filter(has_text="完全访问").wait_for()
        assert mock.responses.get(timeout=3)["success"]
        assert mock.start_params["sandbox"] == "danger-full-access"
        assert mock.model == "small" and mock.params["effort"] == "low"
        assert execution.inner_text() == "原生模式"
        assert "完全访问" in el("#wb-detail .cx-reply textarea").get_attribute("placeholder")
        assert "结束会话" in el("#wb-detail .cx-stop").get_attribute("title")
        el("#wb-detail button").filter(has_text="停止执行").click()
        el("#wb-detail").filter(has_text="已取消").wait_for()
        el("#wb-detail").get_by_text("收起",exact=True).click()
        from docx import Document
        folder = session.runtime / "示例立案"
        folder.mkdir()
        for name in ("1起诉状", "2证明"):
            doc = Document()
            doc.add_paragraph(name[1:])
            doc.save(folder / (name + ".docx"))
        headers = {"Origin":origin, "X-Stella-Tasks":"1"}
        source = dict(folder=str(folder), type="civil")
        files = session.client.post("/api/codex/tasks/filing-files",headers=headers,json=source).json()["items"]
        source["keys"] = [f["key"] for f in files]
        created = session.client.post("/api/codex/tasks",headers=headers,data={"kind":"filing","options":json.dumps(source)})
        assert created.status_code == 200, created.text
        key = created.json()["id"]
        assert mock.responses.get(timeout=3)["success"]
        mock.tool("stella_read_task", task_id=key, page=2)
        assert mock.responses.get(timeout=3)["success"]
        draft = dict(facts=dict(case_name="示例争议",court_name="示例法院",representation_mode="lawyer_agent",
                     agents=[dict(name="示例代理人",practice_number="LAW-A",represented_numbers=["EXAMPLE"])],
                     plaintiffs=[dict(name="测试公司",identity_type="legal_entity")],
                     facts_reason="示例事实"+("长文" * 500)+"末尾内容"),
                     materials=[dict(file_id=2,category="identity",selected=False),dict(file_id=1,category="complaint",selected=True)],
                     review_notes=["file_id 2 需核对 claim_amount <em>仅文本</em>", "",
                                   " file_id 2 需核对 claim_amount <em>仅文本</em> "])
        draft["facts"]["third_parties"] = []
        draft["facts"]["service_contact"] = {"mobile":"", "address":""}
        mock.tool("stella_submit_task",task_id=key,filing_draft=draft)
        received = mock.responses.get(timeout=3)
        assert received["success"] and json.loads(received["contentItems"][0]["text"])["state"]=="review"
        mock.complete()
        el("#workbuddy-refresh").click()
        el(f'[data-id="{key}"]').click()
        preview = el(".cx-preview")
        preview.wait_for()
        text = preview.inner_text()
        for expected in ("示例法院","律师代理","示例代理人","LAW-A","EXAMPLE","法人或其他组织","末尾内容",
                         "2证明.docx","当事人主体资格证明","否","民事起诉状","材料 2","诉请标的额","<em>仅文本</em>"):
            assert expected in text, expected
        assert all(token not in text for token in ("{","file_id","review_notes","claim_amount","lawyer_agent","false"))
        assert text.count("<em>仅文本</em>") == 1 and text.index("诉请标的额") < text.index("示例法院")
        assert "未填写" not in text and "第三人" not in text
        assert not preview.locator("em").count()
        assert el(".cx-lines").inner_text().count("读取任务与材料")==1
        assert "2 次" in el(".cx-lines").inner_text()
        for width in (390,1440):
            page.set_viewport_size({"width":width,"height":850})
            el(".cx-action").evaluate("e=>e.scrollIntoView({block:'center'})")
            assert preview.evaluate("e=>e.scrollWidth<=e.clientWidth+1 && e.scrollHeight>e.clientHeight")
            shot("filing"+str(width))
        el(".cx-action button").filter(has_text="拒绝").click()
        el(".cx-lines").filter(has_text="已拒绝保存").wait_for()
        refused = session.client.post("/api/codex/tasks/details",headers=headers,json={"id":key}).json()
        assert refused["phase"]=="已拒绝保存" and not refused["approval"] and "receipt" not in refused
        page.emulate_media(color_scheme="light")
        page.evaluate("()=>{state.currentArticle={id:8,title:'测试文章'}; openArticleAskPanel(8)}")
        page.locator("#ask-input").fill("这篇文章讲了啥？")
        page.locator("#ask-send-btn").hover()
        handoff = page.get_by_role("button", name="或交给 AI任务中心", exact=True)
        handoff.wait_for()
        assert handoff.locator("img:visible").count() == 2
        shot("article-choice")
        handoff.click()
        el(".wb-chip-article").filter(has_text="测试文章").wait_for()
        el("#wb-relate").click()
        el("#wb-case-options [data-case-index]").first.click()
        assert "整个案件文件夹" in el("#wb-scope-trigger").inner_text()
        assert "Codex 可按需调阅" in el(".wb-chip-case").inner_text()
        def many_documents(route):
            return route.fulfill(json={"review_id":"many","recipient":"Codex","summary":"授权调阅 163 份原件",
                "names":["合同材料/附件"+str(i)+".pdf" for i in range(1,164)], "reviewed":[]})
        page.route("**/api/codex/tasks/case-review", many_documents, times=2)
        with page.expect_request("**/api/codex/tasks/case-review") as review_request:
            el("#wb-send").click()
        assert review_request.value.post_data_json["scope"]["paths"] == ["__CASE_ROOT__"]
        assert not review_request.value.post_data_json.get("with_reviews")
        panel = el("#wb-case-review")
        assert len(el("#wb-grant-files").inner_text().splitlines())==3
        panel.get_by_role("button",name="查看全部 163 份").click()
        assert '附件163.pdf' in el("#wb-grant-files").inner_text()
        panel.get_by_role("button",name="收起清单").click()
        el("#wb-review-facts").click()
        panel.get_by_text("可以直接交办",exact=False).wait_for()
        assert el("#wb-approve-case").is_enabled()
        for width in (390,1440):
            page.set_viewport_size({"width":width,"height":900})
            assert panel.evaluate('e=>e.scrollWidth<=e.clientWidth+1')
            if os.getenv("STELLA_UI_CAPTURE"):
                panel.screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"])/f"{engine}-empty-{width}.png"),scale="css")
        panel.get_by_role("button",name="返回调整").click()
        el("#wb-scope-trigger").click()
        el(".wb-scope-modes").get_by_role("button",name="按需勾选").click()
        el("#wb-scope-tree input.apf-check").first.check()
        el("#wb-scope button").filter(has_text="使用所选").click()
        assert "所选案件材料" in el("#wb-summary").inner_text()
        assert "本案索引" not in el("#wb-summary").inner_text()
        sizes("case-scope")
        el("#wb-send").click()
        el("#wb-case-review").filter(has_text="答辩状.docx").wait_for()
        assert not el("#wb-case-review").get_by_role("group",name="本次成果保存期限").count()
        assert el("#wb-approve-case").inner_text() == "授权并交给 Codex"
        el("#wb-review-facts").click()
        record = el(".wb-review-item").filter(has_text="原文与这句话矛盾")
        record.wait_for()
        assert record.get_attribute("aria-pressed") == "false"
        record.click()
        assert record.get_attribute("aria-pressed") == "true"
        assert "已选 1 条" in el("#wb-case-review").inner_text()
        el("#wb-review-facts").click()
        assert not record.is_visible() and "已选 1 条" in el("#wb-review-facts").inner_text()
        el("#wb-review-facts").click()
        assert record.get_attribute("aria-pressed")=="true"
        shot("case-reviews")
        el("#wb-case-review").get_by_role("button",name="返回调整").click()
        assert el("#wb-request").input_value()=="这篇文章讲了啥？"
        el(".wb-chip-case .wb-remove").click()
        assert el("#wb-scope").is_hidden()
        # The copy button used to wrap the WorkBuddy subtitle and enlarge both rows.
        def shortcut_height():
            cards = el("#wb-grid .wb-card:visible")
            cards.first.wait_for()
            heights = cards.evaluate_all("cards=>cards.map(c=>c.getBoundingClientRect().height)")
            assert len(heights) == 6 and len(set(heights)) == 1 and heights[0] > 0, heights
            assert not el("#wb-grid .wb-grip").count()
            return heights[0]
        size = page.viewport_size
        page.set_viewport_size({"width":1470,"height":900})
        codex_height = shortcut_height()
        el('[data-pin-action="add_todo"]').click()
        assert el('[data-workspace-action="add_todo"]').is_visible()
        assert el("#wb-request").input_value()=="这篇文章讲了啥？"
        el('.ai-switch[data-agent=workbuddy]').click()
        el("#wb-send").filter(has_text="交给 WorkBuddy").wait_for()
        assert el("#wb-summary").inner_text() == "仅指定文章"
        assert not el('[data-workspace-action="add_todo"]').count()
        assert shortcut_height() == codex_height
        page.set_viewport_size(size)
        el('.ai-switch[data-agent=codex]').click()
        el('[data-workspace-action="add_todo"]').wait_for()
        el("#wb-send").filter(has_text="交给 Codex").click()
        el(".cx-chat").wait_for()
        assert el("#wb-period").inner_text() == "本机 7 天"
        article = json.loads(mock.responses.get(timeout=3)["contentItems"][0]["text"])
        assert article["user_request"] == "这篇文章讲了啥？"
        assert article["study"]["article"] == {"id":8,"title":"测试文章"}
        assert article["text"] == "这是全文。"
        mock.emit("item/completed",item=dict(id="intro",type="agentMessage",phase="commentary",
                                            text="我会先读完你选中的文章，再整理作者的主要观点和依据。"))
        el(".cx-commentary").filter(has_text="主要观点").wait_for()
        el(".wb-fullscreen").click()
        shot("article-run")
        page.keyboard.press("Escape")
        cmd = dict(id="local",type="commandExecution",command="hidden-command")
        mock.emit("item/started",item=cmd)
        mock.emit("item/completed",item=dict(cmd,status="completed",durationMs=145))
        mock.tool("stella_submit_task",task_id=mock.key,result="测试文章回答")
        assert mock.responses.get(timeout=3)["success"]
        mock.emit("item/completed",item=dict(id="final",type="agentMessage",phase="final_answer",text="测试文章回答"))
        mock.complete()
        el(".cx-lines .wb-result").filter(has_text="测试文章回答").wait_for()
        assert el(".cx-lines").inner_text().count("测试文章回答")==1
        assert not el(".cx-commentary .wb-result-tools").count()
        el(".cx-lines").get_by_text("在 AI 增强查看",exact=True).wait_for()
        el(".cx-reply textarea").fill("请简要说明依据")
        el(".cx-reply textarea").press("Enter")
        el(".cx-lines").filter(has_text="收到补充问题").wait_for()
        turns = el(".cx-lines").inner_text()
        assert turns.index("测试文章回答") < turns.index("请简要说明依据") < turns.index("收到补充问题")
        el("#wb-categories [data-group=案件]").click()
        el('[data-wb-start="case_visualization"]').click()
        el("#wb-guide").get_by_text("直接输入案情").click()
        el("#wb-options").get_by_text("资金流向图").click()
        el("#wb-request").fill("甲按合同向乙支付货款")
        el("#wb-send").click()
        graph = json.loads(mock.responses.get(timeout=4)["contentItems"][0]["text"])
        assert "fund-flow | 资金流向图" in graph["instruction"] and "party-relationships |" not in graph["instruction"]
        mock.tool("stella_submit_task",task_id=mock.key,result=json.dumps({"diagrams":[
            {"template_id":"fund-flow","document":None,"reason":"缺少付款凭证"}]}))
        assert mock.responses.get(timeout=3)["success"]
        mock.complete()
        el('[data-wb-start="fact_check"]').click()
        project = session.runtime / "本地项目"
        (project / "子目录").mkdir(parents=True)
        (project / "子目录" / "合同.txt").write_text("模拟合同", encoding="utf8")
        (project / "不支持.bin").write_bytes(b"unused")
        folder_chip = el("#wb-materials .wb-chip-folder")
        with patch("backend.platform_files.run",return_value=subprocess.CompletedProcess([],0,str(project),"")):
            el("#wb-guide").get_by_text("选择文件夹", exact=True).click()
            folder_chip.filter(has_text="跳过 1 项").wait_for()
        assert el("#wb-send").is_enabled()
        folder_chip.locator(".wb-folder-label").click()
        el(".wb-folder-list").filter(has_text="子目录/合同.txt").wait_for()
        if engine=="chromium":
            # Use the browser's actual filesystem drag implementation, including the
            # protected drop event and directory batches larger than 100 children.
            tree = session.runtime / "拖入的项目"
            tree.mkdir()
            for i in range(102):
                (tree / f"{i:03}.txt").write_text(f"模拟记录{i}",encoding="utf8")
            area = el("#wb-request")
            area.scroll_into_view_if_needed()
            rect = area.bounding_box()
            drag = page.context.new_cdp_session(page)
            for event in ("dragEnter","dragOver","drop"):
                drag.send("Input.dispatchDragEvent",dict(type=event,x=rect["x"]+15,y=rect["y"]+12,
                    data=dict(files=[str(tree)],items=[],dragOperationsMask=1)))
            drag.detach()
            folder_chip.filter(has_text="102 份").wait_for()
        el("#wb-files").set_input_files([dict(name=name,mimeType="text/plain",buffer=b"example")
                                         for name in ("答辩状.txt","付款凭证.txt")])
        el(".wb-document-picker > button").click()
        el(".wb-document-picker .cx-option").filter(has_text="答辩状.txt").click()
        el("#wb-send").click()
        facts = json.loads(mock.responses.get(timeout=4)["contentItems"][0]["text"])
        assert "待核对文书：附件 答辩状.txt" in facts["user_request"] and "图稿" not in facts["user_request"]
        assert facts["case_materials"]["items"][0]["filename"]=="本地项目/子目录/合同.txt"
        assert facts["case_materials"]["total"]==(103 if engine=="chromium" else 1)
        if engine=="chromium":
            mock.tool("stella_read_case_material",task_id=mock.key,action="read",file_id=103)
            last=json.loads(mock.responses.get(timeout=4)["contentItems"][0]["text"])
            assert last["filename"]=="拖入的项目/101.txt" and last["text"]=="模拟记录101"
        mock.tool("stella_submit_task",task_id=mock.key,result=json.dumps(dict(results=[
            dict(claim="模拟核对",status="not_found",reason="缺少付款凭证",evidence=[])])))
        assert mock.responses.get(timeout=3)["success"]
        mock.complete()
        el('[data-wb-start="knowledge_match"]').click()
        assert el("#wb-send").is_disabled()
        assert "本地知识库" in el("#wb-request").input_value()
        el("#wb-request").fill("请围绕合同争点自主安排检索和交付")
        with page.expect_response(lambda res: res.url.endswith("/api/codex/tasks") and res.request.method == "POST"):
            el("#wb-send").click()
        goal = json.loads(mock.responses.get(timeout=4)["contentItems"][0]["text"])
        assert goal["user_request"] == "请围绕合同争点自主安排检索和交付" and "study" not in goal
        routed = session.client.post("/api/codex/tasks/details",headers=headers,json={"id":mock.key}).json()
        assert routed["workflow"] == "knowledge_match" and routed["title"] == "案件关联知识"
        mock.tool("stella_submit_task",task_id=mock.key,result=json.dumps(dict(
            knowledge_topics=[dict(question="模拟关联知识")],knowledge_recommendations=[])))
        assert mock.responses.get(timeout=3)["success"]
        mock.complete()
        with session.get_db() as db:
            db.execute("ALTER TABLE case_manager_todos ADD COLUMN completed_at TEXT")
            db.execute("UPDATE case_manager_todos SET status='completed',completed_at='2099-12-10'")
        task = session.client.post("/api/codex/tasks",headers=headers,
                                   data={"kind":"deadlines","text":"核对期限"}).json()
        assert mock.responses.get(timeout=3)["success"]
        mock.tool("stella_read_records", type="completed_todos")
        assert mock.responses.get(timeout=3)["success"]
        mock.tool("stella_submit_task",task_id=task["id"],result="回传结果 <i>纯文本</i>")
        assert mock.responses.get(timeout=3)["success"]
        mock.complete()
        el("#workbuddy-refresh").click()
        # A different task was created outside the composer. Keep the open
        # thread in place until the user finishes reading it.
        el("#wb-detail").get_by_text("收起",exact=True).click()
        el(f'.wb-task-row[data-id="{task["id"]}"]').click()
        el(".cx-lines .wb-result").filter(has_text="回传结果 <i>纯文本</i>").wait_for()
        assert not el(".cx-lines .wb-result i").count()
        el('.wb-nav a[href="#workbuddy-activity-title"]').click()
        assert el("#wb-task-states [aria-pressed=true]").inner_text()=="全部"
        assert el("#wb-journal-tabs").count()==0
        conversation = el("#wb-journal .wb-record-toggle").filter(has_text="核对期限")
        conversation.filter(has_text="继续对话").wait_for()
        if os.getenv("STELLA_UI_CAPTURE"):
            el(".workbuddy-panel").screenshot(
                path=str(Path(os.environ["STELLA_UI_CAPTURE"])/f"{engine}-history-list.png"), scale="css")
        with page.expect_response("**/api/codex/tasks/details"):
            conversation.click()
        el(".cx-reply textarea").wait_for()
        el(".cx-reply textarea").fill("继续核对，暂不发送")
        el("#wb-detail .wb-trace-toggle").click()
        el("#wb-detail .wb-linked-trace").filter(has_text="已完成事项").wait_for()
        el("#wb-detail").get_by_text("返回任务与历史").click()
        conversation.wait_for()
        assert conversation.evaluate("b=>b===document.activeElement")
        conversation.click()
        el("#wb-detail .wb-history-back").wait_for()
        assert el(".cx-reply textarea").input_value()=="继续核对，暂不发送"
        el('.cx-reply input[type=file]').set_input_files(
            {"name":"临时补充.txt", "mimeType":"text/plain", "buffer":b"draft only"})
        pending_history=[]
        page.route("**/api/codex/tasks/history", lambda route:pending_history.append(route), times=1)
        with page.expect_request("**/api/codex/tasks/history"):
            el("#wb-detail .wb-history-back").click()
        search=el("#wb-history-search")
        search.focus()
        pending_history.pop().continue_()
        conversation.wait_for()
        assert search.evaluate("e=>e===document.activeElement")
        el(f'#wb-journal .wb-record-toggle[data-id="{routed["id"]}"]').click()
        el("#wb-detail .wb-history-back").wait_for()
        assert not el(".cx-reply textarea").input_value()
        assert not el('.cx-reply input[type=file]').evaluate("e=>e.files.length")
        el("#wb-detail .wb-history-back").click()
        conversation.click()
        el("#wb-detail .wb-history-back").wait_for()
        assert el(".cx-reply textarea").input_value()=="继续核对，暂不发送"
        assert el('.cx-reply input[type=file]').evaluate("e=>Array.from(e.files,f=>f.name)")==["临时补充.txt"]
        el('.cx-reply input[type=file]').set_input_files([])
        el(".cx-reply textarea").fill("")
        el("#wb-detail .wb-history-back").click()
        el("#wb-log").click()
        record = el('#workbuddy-activity-list .wb-record-toggle').filter(has_text="核对近期期限").filter(has_text="已交回")
        record.click()
        el(".wb-live-result").filter(has_text="核对期限").get_by_text("在 AI 增强查看",exact=True).wait_for()
        assert not el(".wb-live-result i").count()
        el(".wb-live-result").get_by_text("继续原对话",exact=True).click()
        el("#wb-detail .wb-history-back").click()
        record.click()
        el(".wb-live-result").get_by_text("继续原对话",exact=True).wait_for()
        line = el('#workbuddy-activity-list .wb-read-lines').filter(has_text="已完成事项")
        assert "2099-12-10" in line.inner_text() and "示例合同争议" in line.inner_text()
        for width in (320, 390, 768, 1440):
            page.set_viewport_size({"width":width, "height":850})
            line.evaluate("e=>e.scrollIntoView({block:'center'})")
            assert line.evaluate("""e => {
                const rows = Array.from(e.children, el => el.getBoundingClientRect());
                return rows.length === 3 && e.scrollWidth <= e.clientWidth + 1 &&
                  rows.every((r,i) => !i || r.top >= rows[i-1].bottom);
            }"""), (engine,width)
            if width in (390, 1440):
                shot("activity-details" + str(width))
        record.click()
        assert not el(".wb-live-result:visible").count()
        el('#workbuddy-activity-list .wb-record-toggle').filter(has_text="法律研究").filter(has_text="已交回").click()
        el(".wb-live-result").filter(has_text="这篇文章讲了啥").get_by_text("在 AI 增强查看",exact=True).wait_for()
        assert "指定文章 · 测试文章" in el(".wb-record-steps:visible").inner_text()
        el(".wb-live-result button").filter(has_text="在 Codex 中继续").click()
        el(".wb-live-result").filter(has_text="未开启只读连接").wait_for()
        assert "测试文章回答" in el('.wb-live-result textarea').input_value()
        el('.wb-nav a[href="#wb-connect-title"]').click()
        el('#cx-bridge button').filter(has_text="注册并开启").click()
        el("#cx-bridge").filter(has_text="已开启").wait_for()
        assert not desktop_search(session)
        el('.wb-nav a[href="#workbuddy-activity-title"]').click()
        el("#wb-log-back").click()
        el("#wb-history-filter").click()
        el("#wb-saved-only").click()
        el("#wb-history-filter").click()
        query = el("#wb-history-search")
        query.fill("测试文章回答")
        query.press("Enter")
        el('#wb-journal .wb-record-toggle').click()
        el('#wb-journal .wb-history-turns').filter(has_text="测试文章回答").wait_for()
        el('#wb-journal button').filter(has_text="继续原对话").wait_for()
        saved_turns = el("#wb-journal .wb-history-turns")
        assert saved_turns.locator(".wb-assistant").count() == 1
        assert "hidden-command" not in saved_turns.text_content()
        toggle = saved_turns.locator(".cx-progress-toggle")
        toggle.press("Enter")
        assert saved_turns.locator(".cx-commentary").is_hidden()
        assert saved_turns.get_by_text("测试文章回答",exact=True).is_visible()
        toggle.press("Space")
        saved_turns.locator(".cx-status .cx-tool-summary").click()
        saved_turns.locator(".cx-status li").filter(has_text="已完成 · 145 毫秒").wait_for()
        assert not saved_turns.locator(".cx-commentary .wb-result-tools").count()
        turns = saved_turns.inner_text()
        assert turns.count("测试文章回答")==1
        assert turns.index("测试文章回答") < turns.index("请简要说明依据") < turns.index("收到补充问题")
        el('#wb-journal button').filter(has_text="更多操作").click()
        remove = el('#wb-journal button').filter(has_text="删除本机副本")
        remove.click()
        el("#wb-journal").filter(has_text="无法恢复").wait_for()
        page.keyboard.press("Escape")
        assert remove.evaluate("e=>e===document.activeElement")
        el('#wb-journal button').filter(has_text="允许客户端读取").click()
        el('#wb-journal').get_by_role('button',name='取消',exact=True).click()
        assert not desktop_search(session)
        el('#wb-journal button').filter(has_text="允许客户端读取").click()
        el('#wb-journal button').filter(has_text="确认允许").click()
        el('#wb-journal .wb-record-toggle').click()
        el('#wb-journal button').filter(has_text="更多操作").click()
        el('#wb-journal button').filter(has_text="停止客户端读取").wait_for()
        assert len(desktop_search(session)) == 1
        el('#wb-journal button').filter(has_text="在 Codex 中继续").click()
        el('#wb-journal button').filter(has_text="原任务").click()
        assert "这篇文章讲了啥" not in el('#wb-journal textarea[readonly]').input_value()
        assert "测试文章回答" in el('#wb-journal textarea[readonly]').input_value()
        el('#wb-journal button').filter(has_text="打开并准备交接").click()
        el('#wb-journal').filter(has_text="已预填的指令").wait_for()
        el('#wb-journal').evaluate("e=>e.scrollIntoView({block:'center'})")
        sizes("history")
        el('.ai-switch[data-agent=workbuddy]').click()
        el('#wb-journal[aria-label="WorkBuddy · 任务与历史"]').wait_for(state="attached")
        assert query.input_value()=="" and el("#wb-applied").is_hidden()
        assert not el('#wb-journal textarea').count()
        el('.ai-switch[data-agent=codex]').click()
        el('#wb-journal[aria-label="Codex · 任务与历史"]').wait_for(state="attached")
        assert query.input_value()=="" and el("#wb-applied").is_hidden()

        # Simulate expired sessions without advancing the clock of the running server.
        # Keep the saved answer and its retrieval on the actual temporary profile.
        saved = session.client.post("/api/codex/tasks/history", headers=headers,
                                    json={"query":"测试文章回答"}).json()["items"][0]
        live = session.client.get("/api/codex/tasks", headers=headers).json()["items"][0]
        expired = [dict(id=f"{i:064x}", kind="custom", title="自定义任务", state="expired", past=True,
                        created_at=f"2001-01-{i:02d}T12:00:00") for i in range(7,0,-1)]
        buddy = [dict(id=f"{i+20:064x}", kind="custom", title="WorkBuddy 旧任务", state="expired", past=True,
                      created_at=f"2001-02-{i:02d}T12:00:00") for i in range(8,0,-1)]
        recent["/api/codex/tasks"] = dict(items=[live], past=[dict(saved,past=True,archived=True,state="done"), *expired])
        recent["/api/workbuddy/tasks"] = dict(items=[], past=buddy)
        el('.wb-nav a[href="#wb-quick-title"]').click()
        rows = el("#wb-journal > .wb-journal-item > .wb-saved-row > .wb-record-toggle")
        assert el("#wb-more-tasks").count()==0
        codex_ids = [live["id"], saved["id"]]
        rows.first.wait_for()
        assert rows.evaluate_all("rows=>rows.map(row=>row.dataset.id)") == [live["id"]]
        assert el("#wb-history-search").is_hidden()
        for width in (320,390,1440):
            page.set_viewport_size({"width":width,"height":900})
            assert el(".wb-latest-only").evaluate("e=>e.scrollWidth<=e.clientWidth+1 && document.documentElement.scrollWidth<=innerWidth+1")
            assert el("#wb-all-conversations").is_visible()
            if os.getenv("STELLA_UI_CAPTURE"):
                el(".wb-latest-only").evaluate("e=>e.scrollIntoView({block:'end'})")
                shot(f"latest-{width}")
        el("#wb-all-conversations").click()
        rows.nth(1).wait_for()
        assert rows.evaluate_all("rows=>rows.map(row=>row.dataset.id)") == codex_ids
        rows.nth(1).locator(".wb-row-action").filter(has_text="继续对话").click()
        stored = el("#wb-saved-"+saved["id"])
        stored.filter(has_text="测试文章回答").wait_for()
        assert stored.locator(".wb-history-reply textarea").evaluate("e=>e===document.activeElement")
        turns = stored.locator(".wb-history-turns").inner_text()
        assert turns.count("测试文章回答") == 1
        assert turns.index("测试文章回答") < turns.index("请简要说明依据") < turns.index("收到补充问题")
        assert stored.locator(".cx-commentary").count() == 1
        assert not stored.locator(".cx-commentary .wb-result-tools").count()
        rows.nth(1).click()
        # A restart can replace an open task with its last authorized checkpoint.
        # Nothing below sends a second request or grants desktop access.
        rows.nth(0).click()
        record=live["record_id"]
        el("#wb-detail .wb-history-back").wait_for()
        assert page.evaluate("sessionStorage.getItem('stella.tasks.codex.detail')")==record
        checkpoint.update(id=record+"f"*32,record_id=record,title="起草文书",kind="custom",drafting=True,
                          state="failed",interrupted=True,archived=True,draft_temporary=True,desktop=True,
                          created_at=live["created_at"],request="匿名起草要求",result="",revision=1,
                          chat=[dict(who="codex",text="匿名中断前的消息")])
        original=recent["/api/codex/tasks"]
        recent["/api/codex/tasks"]=dict(items=[],past=[dict(checkpoint,past=True)])
        el("#workbuddy-refresh").click()
        rows.filter(has_text="已中断").wait_for()
        interrupted=el("#wb-detail")
        interrupted.filter(has_text="匿名中断前的消息").wait_for()
        interrupted.filter(has_text="这条对话未保存文书文件").wait_for()
        interrupted.get_by_text("复用起草要求",exact=True).wait_for()
        interrupted.locator(".wb-history-reply").filter(has_text="中断的操作不会重做").wait_for()
        assert "在 Codex 中继续" not in interrupted.inner_text()
        rows.first.click()
        el("#wb-journal .wb-history-turns").filter(has_text="匿名中断前的消息").wait_for()
        assert interrupted.is_hidden() and rows.count()==1
        el('.wb-nav a[href="#workbuddy-activity-title"]').click()
        el('#wb-task-states button[value="failed"]').click()
        el(f'#wb-journal .wb-record-toggle[data-id="{checkpoint["id"]}"]').click()
        stored=el(f'#wb-saved-{checkpoint["id"]}')
        stored.get_by_text("更多操作",exact=True).click()
        assert "在 Codex 中继续" not in stored.inner_text() and "客户端读取" not in stored.inner_text()
        assert "带上对话新建" not in stored.inner_text()
        checkpoint.clear()
        recent["/api/codex/tasks"]=original
        el('.wb-nav a[href="#wb-quick-title"]').click()
        rows.first.wait_for()
        assert rows.evaluate_all("rows=>rows.map(row=>row.dataset.id)") == [live["id"]]
        el("#wb-all-conversations").click()
        rows.nth(1).wait_for()
        assert el("#wb-task-states button[value=all]").get_attribute("aria-pressed")=="true"
        assert rows.evaluate_all("rows=>rows.map(row=>row.dataset.id)") == codex_ids
        el('.wb-nav a[href="#wb-quick-title"]').click()
        # An operation-only entry never becomes a conversation, even during an agent change.
        rows.first.wait_for()
        assert rows.count()==1
        el("body").evaluate("e=>Object.defineProperty(e.ownerDocument,'hidden',{value:true,configurable:true})")
        el('.ai-switch[data-agent=workbuddy]').click()
        el("#workbuddy-activity-message").filter(has_text="还没有任务").wait_for()
        assert not rows.count() and el("#wb-detail").is_hidden()
        el('.ai-switch[data-agent=codex]').click()
        rows.first.wait_for()
        assert rows.evaluate_all("rows=>rows.map(row=>row.dataset.id)") == [live["id"]]
        el("body").evaluate("e=>delete e.ownerDocument.hidden")
        el('.wb-nav a[href="#workbuddy-activity-title"]').click()
        rows.nth(1).wait_for()
        assert rows.evaluate_all("rows=>rows.map(row=>row.dataset.id)") == codex_ids
        assert el("#wb-recent").is_hidden()
        recent.clear()
        # Reply with the saved-only filter without copying a prompt or changing threads.
        page.set_viewport_size({"width":1600,"height":880})
        el("#wb-history-filter").click()
        el("#wb-saved-only").click()
        el("#wb-history-filter").click()
        query.fill("回传结果")
        query.press("Enter")
        record=el("#wb-journal .wb-record-toggle").filter(has_text="核对期限")
        record.click()
        composer=el("#wb-journal .wb-history-reply textarea")
        composer.wait_for()
        assert composer.evaluate("""e=>e.closest('.wb-sheet').clientWidth -
                e.closest('.wb-sheet').querySelector('.wb-history-turns').clientWidth<45""")
        composer.fill("请按时间顺序整理")
        composer.dispatch_event("keydown",{"key":"Enter","isComposing":True})
        composer.press("Shift+Enter")
        assert composer.input_value()=="请按时间顺序整理\n"
        composer.type("并标出最早的期限")
        shot("inline-reply")
        with page.expect_response("**/api/codex/tasks/continue") as sent:
            composer.press("Enter")
        assert sent.value.ok and sent.value.json()["id"]==task["id"], sent.value.text()
        el("#wb-detail .cx-lines").filter(has_text="收到补充问题").wait_for()
        assert "并标出最早的期限" in el("#wb-detail .cx-lines").inner_text()
        el("#wb-detail .wb-history-back").click()
        record.click()
        el("#wb-journal .wb-history-turns").filter(has_text="收到补充问题").wait_for()
        assert record.count()==1 and composer.input_value()==""
        el("#wb-pleadings").click()
        el("#wb-pleadings[aria-current=page]").wait_for()
        el(".pl-heading").wait_for()
        el("#wb-request").fill("请起草民事上诉状和质证意见")
        assert el(".pl-pick input:checked").count()==2
        assert el("#wb-send").is_enabled() and el("#wb-copy-task").is_hidden()
        assert el("#cx-models").is_visible() and el("#cx-mode").is_visible()
        if os.getenv("STELLA_UI_CAPTURE"):
            page.locator("#toast-container > div").first.wait_for(state="hidden",timeout=7000)
        sizes("draft")
        el('.ai-switch[data-agent=workbuddy]').click()
        el("#wb-send").filter(has_text="去 WorkBuddy").wait_for()
        assert el("#wb-request").input_value()=="请起草民事上诉状和质证意见"
        el('[data-goal=challenge] input:checked').wait_for()
        assert el("#wb-copy-task").is_visible()
        el('.wb-nav a[href="#wb-quick-title"]').click()
        assert el("#wb-request").input_value()==""
        el('.ai-switch[data-agent=codex]').click()
        el("#cx-mode").wait_for()
        # A case-only grant changes only this dispatch. Intercept it before creating a task.
        if execution.inner_text() != "原生模式":
            choose_mode("原生模式")
        el("#wb-request").fill("核对已收金额")
        el("#wb-relate").click()
        el("#wb-case-options [data-case-index]").first.click()
        el("#wb-send").click()
        el("#wb-case-only").click()
        assert "关闭终端" in el("#wb-case-review").inner_text()
        el("#wb-review-facts").click()
        el(".wb-review-item").first.click()
        shot("case-only")
        page.route("**/api/codex/tasks", lambda route: route.fulfill(status=422, json={"detail":"模拟核对完成"}), times=1)
        with page.expect_request(lambda r:r.method=="POST" and urlsplit(r.url).path=="/api/codex/tasks") as submission:
            el("#wb-approve-case").click()
        assert submission.value.headers.get("x-stella-codex-mode")=="isolated"
        el("#wb-prepare-status").filter(has_text="模拟核对完成").wait_for()
        assert execution.inner_text()=="原生模式"
        el(".wb-chip-case .wb-remove").click()
        el("#wb-request").fill("")
        el("#wb-pleadings").filter(has_text="继续起草").click()
        el('[data-goal=appeal] input:checked').wait_for()
        assert el("#wb-request").input_value()=="请起草民事上诉状和质证意见"
        page.route("**/api/codex/tasks/pleading-context",lambda route:route.fulfill(json={
            "current_stage":"一审","clients":[{"name":"甲公司","role":"原告"}],
            "binding":"fixture","access":"agent_read_v1","output":"本案工作成果"}))
        el("#wb-request").fill("")
        el("#wb-relate").click()
        el("#wb-case-options [data-case-index]").first.click()
        el(".pl-role").filter(has_text="原告").wait_for()
        el(".pl-materials summary").filter(has_text="整个案件文件夹").wait_for()
        el("#wb-send:not(:disabled)").wait_for()
        choose("#cx-models","选择模型","test-model")
        choose("#cx-models","选择思考强度","中")
        assert "思考强度 · 中" in el("#cx-models").inner_text()
        sizes("draft-case")
        el(".pl-option").filter(has_text="发送前选择我确认过的记录").click()
        el("#wb-send").click()
        el(".wb-review-item").first.wait_for()
        assert el(".wb-review-item").first.get_attribute("aria-pressed")=="false"
        el("#wb-case-review").get_by_role("button",name="返回调整").click()
        position=el("#wb-send").bounding_box()["y"]-el("#wb-request").bounding_box()["y"]
        el(".pl-writing summary").click()
        assert el("#wb-send").bounding_box()["y"]-el("#wb-request").bounding_box()["y"]==position
        el('.wb-nav a[href="#wb-connect-title"]').click()
        el('#workbuddy-revoke').click()
        el('#wb-revoke-confirm').click()
        brand("Workbuddy 任务中心",["workbuddy"])
        # A stale Kimi login must be recoverable without granting access to the old account.
        kimi = dict(agent="kimi", installed=True, enabled=True, registered=False, changed_account=True,
                    task_handoff=True, permissions={}, shortcuts=[])
        def kimi_settings(route):
            if route.request.method == "DELETE":
                kimi.update(enabled=False, changed_account=False)
            route.fulfill(json=kimi)
        page.route("**/api/kimi/settings", kimi_settings)
        page.route("**/api/kimi/check", lambda r:r.fulfill(json=dict(kimi, signed_in=True, method="Kimi Code")))
        page.route("**/api/kimi/check", lambda r:r.fulfill(status=503, json={"detail":"登录配置已失效"}), times=1)
        page.route("**/api/kimi/login", lambda r:r.fulfill(json={"url":"https://example.invalid/login","code":"DEMO-CODE"}))
        el('.ai-switch[data-agent=kimi]').click()
        el("#cx-status").filter(has_text="撤销").wait_for()
        assert el("#cx-login").is_hidden() and el("#cx-access").is_hidden()
        el("#workbuddy-revoke").click()
        el("#wb-revoke-confirm").click()
        el("#cx-login").wait_for()
        el("#cx-check").click()
        el("#workbuddy-status").filter(has_text="登录配置已失效").wait_for()
        assert el("#cx-login").is_enabled() and el("#cx-login").is_visible() and el("#cx-access").is_hidden()
        el("#cx-check").click()
        el("#cx-access").wait_for()
        el("#cx-login").filter(has_text="重新登录").click()
        el("#kimi-device-code").filter(has_text="DEMO-CODE").wait_for()
        assert el("#cx-access").is_hidden()
        el('.wb-nav a[href="#workbuddy-access-title"]').click()
        assert el("#wb-save").is_hidden()
        el("#cx-check").click()
        el("#cx-access").click()
        el("#wb-save").wait_for()
        brand("Workbuddy 任务中心",["workbuddy"])
        assert not errors,errors
        print(engine, "eight toolbar states, agent choice, live progress, background notices, approval, reply, interrupt, revoke and sizes OK")
    except Exception:
        print(errors,page.locator("body").inner_text()[:1000] if not page.locator("iframe.workbuddy-frame").count()
              else el("body").inner_text()[:1000])
        shot("failure")
        raise
    finally:
        page.close()


if __name__ == "__main__":
    assert os.getenv("STELLA_RUN_BROWSER_TESTS") == "1"
    with sync_playwright() as pw:
        for engine in (("chromium",) if os.getenv("STELLA_CHROMIUM_ONLY") else ("chromium","webkit")):
            executable = os.getenv("STELLA_TEST_BROWSER_PATH") if engine == "webkit" else None
            if executable:
                assert Path(executable).resolve().name == "pw_run.sh"
            test = WorkBuddyConnectorTests()
            test.setUp()
            mock = Server()
            try:
                with patch("backend.codex_tasks.executable",return_value="fixture"), \
                     patch("backend.codex_history.launch"), patch("backend.codex_history.register"), \
                     patch("backend.codex_tasks.AppServer",return_value=mock), test.client, \
                     getattr(pw,engine).launch(headless=True, executable_path=executable) as browser:
                    with server_for(test):
                        check(browser,test,mock,engine)
            finally:
                test.doCleanups()
