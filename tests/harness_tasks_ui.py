"""Offline DeepSeek Harness task center flows, using only synthetic, intercepted responses."""
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


FRONT = Path(__file__).resolve().parents[1] / "frontend"
ORIGIN = "http://127.0.0.1:17758"


def check(page):
    errors, posts, task_headers = [], [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(4500)
    page.set_viewport_size(dict(width=1440,height=900))

    def capture(label):
        if os.getenv("STELLA_UI_CAPTURE"):
            page.screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"])/f"harness-{label}.png"), scale="css")
    grants = dict(codex=True, workbuddy=True, kimi=True, harness=False)
    profile = dict(installed=False, signed_in=True, auth_mode="stella", stella_available=True,
                   has_key=False, history_available=True, install_bytes=12345678, permissions={})
    models = [dict(name="测试模型", model="fixture", efforts=["low", "high"], default="low")]
    task = dict(id="WB"+"b"*16, agent="harness", kind="custom", title="示例核对", state="reading",
                created_at="2099-01-04T08:00:00", remaining=7200, model="fixture", mode="native",
                effort="low", revision=1, running=True, can_reply=True, phase="逐笔核对", chat=[],
                request="根据模拟材料核对", goal=dict(round=1, limit=7, paused=False, reason=""),
                usage=dict(input_tokens=84, output_tokens=16))
    saved = dict(task,id="c"*64,title="本机样本",archived=True,interrupted=True,running=False,state="done",goal=None,
                 can_reply=False,chat=[dict(who="user",text="模拟问题"),dict(who="harness",text="**模拟答复**")])
    continued = dict(task,id="WB"+"d"*16,title="重新复核",goal=None,context_only=True,clipped=True,chat=saved["chat"][:])
    tasks = []

    def handle(route):
        req = route.request
        if not req.url.startswith(ORIGIN + "/"):
            return route.abort()
        path = urlsplit(req.url).path
        if path == "/workbuddy-manager":
            return route.fulfill(path=FRONT/"workbuddy-manager.html")
        if path.startswith("/static/"):
            asset = (FRONT / path[8:]).resolve()
            if FRONT in asset.parents and asset.is_file():
                return route.fulfill(path=asset)
            return route.abort()
        if path == "/api/ai-task-center":
            return route.fulfill(json=grants)
        parts = path.split("/", 3)
        if len(parts) != 4 or parts[2] not in grants:
            return route.fulfill(json={"items":[]})
        agent, op = parts[2:]
        if req.method != "GET" and op!="tasks/history":
            posts.append((agent, op, req.post_data_json if op != "tasks" else None))
        if op in ("settings","check","install","auth","logout","uninstall"):
            if req.method != "GET" and op!="tasks/history":
                assert agent == "harness"
                if op == "install":
                    profile["installed"] = True
                if op == "uninstall":
                    profile["installed"] = False
                if op == "auth":
                    data = req.post_data_json
                    profile["auth_mode"] = data["auth_mode"]
                    if "api_key" in data:
                        profile["has_key"] = bool(data["api_key"])
                    profile["signed_in"] = data["auth_mode"] == "stella" or (data["auth_mode"] == "key" and profile["has_key"])
                if op == "logout":
                    profile["signed_in"] = False
                if op == "settings":
                    grants[agent] = req.method == "PUT"
                    profile["permissions"] = req.post_data_json if grants[agent] else {}
            enabled = grants[agent]
            result = dict(agent=agent, enabled=enabled, registered=enabled, installed=True, signed_in=True,
                          model_options=models, model_preview=models, task_handoff=True, permissions={},
                          shortcuts=[dict(id="custom", title="示例任务", subtitle="示例", group="案件", scopes=[])])
            if agent == "harness":
                result.update(profile)
            return route.fulfill(json=result)
        if op == "login":
            profile["signed_in"] = True
            return route.fulfill(json=dict(url="https://platform.deepseek.com/dsh/authorize?sample=1"))
        if op == "test-model":
            return route.fulfill(json={"ok":True})
        if op == "tasks" and req.method == "GET":
            return route.fulfill(json={"items":tasks if agent == "harness" else []})
        if agent != "harness":
            return route.fulfill(json={"items":[]})
        if op == "tasks/history":
            return route.fulfill(json=dict(items=[saved]))
        if op == "tasks/saved":
            return route.fulfill(json=saved)
        if op == "tasks/details":
            return route.fulfill(json=next(item for item in tasks if item["id"] == req.post_data_json["id"]))
        if op == "tasks/download":
            payload=req.post_data_json
            return route.fulfill(body=str((payload["turn"],payload["file_version"])).encode(),content_type="application/octet-stream")
        if op == "tasks/continue":
            continued["chat"].append(dict(who="user",text=req.post_data_json["text"]))
            tasks.insert(0,continued)
            return route.fulfill(json=continued)
        if op == "tasks":
            tasks.append(task)
            task_headers.append(req.headers)
        elif op == "tasks/pause":
            task["goal"].update(paused=True, reason="等待继续")
        elif op == "tasks/resume":
            task["goal"].update(paused=False, reason="", round=2)
        elif op == "tasks/reply":
            task["chat"].append(dict(who="user",text=req.post_data_json["text"]))
            task.update(file_versions=[dict(turn=i,filename="核对表.xlsx",file_version=v) for i,v in ((0,1),(1,1),(1,2))])
            task.update(queued=True,question=dict(key="q1",title="核对哪些项目？",multiple=True,
                        options=[dict(label="金额"),dict(label="日期")]))
        elif op == "tasks/answer":
            if req.post_data_json["key"] == "q1":
                task.update(queued=False,question=dict(key="q2",plan=True,title="先对日期，再核金额。",allow_text=False))
            else:
                task.update(question=None,approval=dict(key="w1",title="记一条待办",fields=dict(title="示例待办")))
        elif op == "tasks/approve":
            task.update(approval=None)
        elif op == "tasks/interrupt":
            task.update(state="cancelled",phase="已取消",running=False,can_reply=False)
        else:
            return route.fulfill(status=404,json={"detail":"未处置的测试请求 "+op})
        task["revision"] += 1
        return route.fulfill(json=task)

    page.route("**/*",handle)
    el = page.locator
    page.goto(ORIGIN+"/workbuddy-manager")
    expect(el(".ai-switch:visible")).to_have_count(3)
    el(".ai-switch[data-agent=harness]").click()
    expect(el("#harness-install")).to_be_visible()
    assert not posts
    capture("first-use")
    el("#harness-install").click()
    expect(el("#harness-methods")).to_be_visible()
    capture("settings")
    assert posts.pop() == ("harness","install",dict(authorize_connection=True))
    el('[data-auth=key]').click()
    el('#harness-key').fill("fixture-only-value")
    el('#harness-save').click()
    expect(el('#harness-clear')).to_be_visible()
    expect(el('#harness-key')).to_have_value("")
    assert "fixture-only-value" not in page.evaluate("JSON.stringify(localStorage)")
    el("#harness-clear").click()
    expect(el("#harness-clear")).to_be_hidden()
    el("[data-auth=account]").click()
    el("#harness-login").click()
    expect(el("#cx-auth")).to_have_attribute("href","https://platform.deepseek.com/dsh/authorize?sample=1")
    el("#cx-check").click()
    expect(el("#harness-logout")).to_be_visible()
    el("#harness-logout").click()
    el("[data-auth=stella]").click()
    el("#harness-apply").click()
    el("#cx-access").click()
    el("#wb-save").click()
    expect(el("#wb-send")).to_have_text("交给 DeepSeek Harness")
    expect(el("#cx-mode")).to_contain_text("原生模式")
    expect(el("#cx-hint")).to_contain_text("Stella")
    expect(el("#wb-period")).to_have_text("长期保留")
    assert all(not granted for granted in profile["permissions"].values())
    el("#wb-files").set_input_files([dict(name=f"付款凭证{i}.txt",mimeType="text/plain",buffer=b"demo") for i in range(12)])
    el("#wb-request").fill("列出文件名")
    expect(el("#harness-reason")).to_be_empty()
    el("#wb-request").fill("逐笔比对流水、修订清单并复核起诉状")
    expect(el("#harness-reason")).to_contain_text("多份材料")
    capture("task")
    expect(el("#harness-toggle")).to_have_attribute("aria-pressed","false")
    el("#harness-dismiss").click()
    el("#wb-request").fill("逐笔比对并修订")
    expect(el("#harness-reason")).to_be_empty()
    el("#harness-toggle").click()
    el("#harness-more").click()
    expect(el("#harness-rounds")).to_have_text("7")
    el("#cx-mode").click()
    expect(el(".cx-mode-picker")).to_contain_text("不加载个人插件")
    el(".cx-option").filter(has_text="完全访问").click()
    el("#wb-send").click()
    expect(el("#cx-full-risk")).to_contain_text("DeepSeek Harness")
    el("#cx-confirm-full button[value=cancel]").click()
    assert not task_headers
    for mode in ("隔离模式","原生模式"):
        el("#cx-mode").click()
        el(".cx-mode-picker .cx-option").filter(has_text=mode).click()
        expect(el("#cx-mode")).to_contain_text(mode)
    for width in (320, 390, 820, 1440):
        page.set_viewport_size(dict(width=width,height=900))
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), width
    el("#wb-send").click()
    goal = el("#wb-detail .harness-progress")
    expect(goal).to_contain_text("输入 84")
    assert task_headers[0]["x-stella-goal-rounds"] == "7"
    assert task_headers[0]["x-stella-codex-mode"] == "native"
    expect(el("#harness-toggle")).to_have_attribute("aria-pressed","false")
    goal.get_by_text("暂停执行").click()
    expect(goal).to_contain_text("已暂停")
    goal.get_by_text("继续执行").click()
    expect(goal).to_contain_text("第 2 / 7 轮")
    el(".cx-reply textarea").fill("请核对")
    el(".cx-reply textarea").press("Enter")
    expect(goal).to_contain_text("已排队")
    expect(el("#wb-detail .cx-turn-output + .cx-user")).to_have_text("请核对")
    for turn,version in ((0,1),(1,1),(1,2)):
        label="下载 核对表.xlsx"+(f" · 版本 {version}" if turn else "")
        with page.expect_download() as download:
            el(f'#wb-detail .cx-turn-output[data-turn="{turn}"]').get_by_text(label,exact=True).click()
        assert download.value.path().read_bytes()==str((turn,version)).encode()
        assert next(data for _,op,data in reversed(posts) if op=="tasks/download")==dict(
            id=task["id"],turn=turn,filename="核对表.xlsx",file_version=version)
    el(".task-question-options button").nth(0).click()
    el(".task-question-options button").nth(1).click()
    el(".task-question textarea").fill("全部")
    el(".task-question-actions .btn-primary").click()
    expect(el(".task-question")).to_contain_text("先对日期")
    assert posts[-1][2] == dict(id=task["id"],key="q1",choices=[0,1],text="全部")
    el(".task-question-actions .btn-secondary").click()
    expect(el(".cx-action")).to_contain_text("确认保存")
    assert posts[-1][2]["allow"] is False
    el(".cx-action").get_by_role("button",name="拒绝").click()
    el(".cx-stop").click()
    expect(el("#wb-detail")).to_contain_text("已取消")
    el('.wb-nav a[href="#workbuddy-activity-title"]').click()
    expect(el('#wb-journal')).to_be_visible()
    el("#wb-journal .wb-record-toggle").filter(has_text="本机样本").click()
    expect(el(".wb-history-reply")).to_contain_text("仅沿用已保存问答")
    expect(el(".wb-history-reply")).to_contain_text("中断的操作不会重做")
    el(".wb-history-reply textarea").fill("重新复核")
    el(".wb-history-reply .cx-send").click()
    expect(el("#wb-detail .cx-lines")).to_contain_text("重新复核")
    expect(goal).to_contain_text("最近 60000 字符")
    assert next(data for _,op,data in posts if op=="tasks/continue") == dict(id=saved["id"],revision=1,text="重新复核")
    el('.wb-nav a[href="#wb-connect-title"]').click()
    expect(el("#harness-uninstall")).to_be_visible()
    el("#harness-uninstall").click()
    expect(el("#harness-remove")).to_contain_text("撤销授权")
    el("#harness-keep").click()
    assert grants["harness"]
    el("#kimi-test-model").click()
    expect(el("#kimi-test-result")).to_contain_text("测试通过")
    el("#workbuddy-revoke").click()
    el("#wb-revoke-confirm").click()
    el("#harness-uninstall").click()
    el("#harness-confirm").click()
    expect(el("#harness-install")).to_be_visible()
    el("#harness-history").click()
    expect(el('#wb-task-states')).to_be_hidden()
    expect(el('#wb-journal .wb-edit-draft')).to_have_count(0)
    saved.update(opening_request="请先起草方案",request="模拟问题",draft_turn=1,
                 draft_version=dict(case_id=1,version_id="v1"))
    saved["chat"].append(dict(who="user",text="再核对一下"))
    el("#wb-journal .wb-record-toggle").filter(has_text="本机样本").click()
    expect(el(".wb-history-turns .cx-user")).to_have_text(["请先起草方案","模拟问题","再核对一下"])
    expect(el(".wb-history-turns .cx-turn-output + .cx-user")).to_have_text("再核对一下")
    expect(el(".wb-history-turns .cx-turn-output")).to_contain_text("仍可在本案中查看")
    expect(el(".wb-history-turns")).to_contain_text("模拟答复")
    expect(el(".wb-history-actions,.wb-result-tools,.wb-history-reply")).to_have_count(0)
    profile.update(managed=True)
    page.goto(ORIGIN+"/workbuddy-manager#harness-connect-title")
    page.reload()
    expect(el("#harness-install")).to_be_hidden()
    expect(el("#harness-uninstall")).to_be_visible()
    expect(el("#cx-status")).to_contain_text("请先卸载")
    assert not errors, errors


if __name__ == "__main__":
    assert os.getenv("STELLA_RUN_BROWSER_TESTS") == "1"
    with sync_playwright() as pw, pw.chromium.launch(headless=True) as browser:
        check(browser.new_page(reduced_motion="reduce",service_workers="block"))
    print("Harness onboarding, credentials, task controls, history and read-only uninstall OK")
