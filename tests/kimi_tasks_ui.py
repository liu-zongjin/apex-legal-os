"""Opt-in task center exercise. Every browser request is fulfilled by a fictional fixture."""
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


FRONT = Path(__file__).resolve().parents[1] / "frontend"
ORIGIN = "http://127.0.0.1:17753"


def check(page):
    errors, sent, changes = [], [], []
    grants = dict(codex=True, workbuddy=True, kimi=False)
    permissions = dict(codex={}, workbuddy=dict(create_todo=True), kimi={})
    signed_in = installed = False
    installations, probes = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(4500)
    models = {
        "kimi": [{"name":"Kimi Sample", "model":"kimi-code/fixture", "efforts":["low","high"], "default":"low"}],
        "codex": [{"name":"Codex Sample", "model":"fixture", "efforts":["high"], "default":"high"}],
        "workbuddy": [],
    }
    page.add_init_script("""localStorage.setItem('stella.taskAgent','codex');
      localStorage.setItem('stella.workbuddy.permissionsReviewed','1');
      localStorage.setItem('stella.tasks.kimi.keep','"7"');
      localStorage.setItem('stella.codex.modelChoice','{"model":"fixture","effort":"high"}')""")
    task = dict(id="WB"+"b"*16, agent="kimi", title="虚构待办", kind="add_todo", created_at="2099-01-02T10:00:00",
                running=True, phase="等待审批", state="reading", remaining=3600, model="kimi-code/fixture",
                effort="high", mode="isolated", revision=1, request="提醒核对示例", chat=[
                    dict(who="kimi",text="核对中",phase="commentary")],
                approval=dict(key="example", title="记一条待办", fields=dict(title="核对示例")))
    saved = dict(task,id="c"*64,title="匿名历史",archived=True,state="done",running=False,approval=None,
                 chat=[dict(who="user",text="示例追问"),dict(who="kimi", text="**存档答复**")])
    failed = dict(task, id="WB"+"d"*16, kind="custom", title="登录中断", phase="未完成",
                  running=False, state="failed", interrupted=True, approval=None, chat=[],
                  request="虚构问题", result="Kimi 登录已失效，请重新登录。")
    partial = dict(failed, id="WB"+"e"*16, title="部分答复后中断", result="Kimi 连接中断。",
                   chat=[dict(who="kimi", phase="partial_answer", text="**已核实部分**")])
    archived_failure = dict(failed, id="f"*64, archived=True,
                            result="Kimi 尚未登录或登录已失效，请在连接管理中重新登录。")

    def handle(route):
        nonlocal signed_in, installed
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
        if len(parts) != 4 or parts[2] not in models:
            return route.fulfill(json={"items":[]})
        agent, op = parts[2:]
        if op == "test-model":
            probes.append((agent, req.method, req.post_data_json))
            if len(probes) == 1:
                return route.fulfill(status=503, json={"detail":"当前订阅暂时无法使用 Kimi Code。"})
            return route.fulfill(json={"ok":True})
        if op == "install":
            installations.append((agent, req.method, req.post_data_json))
            installed = True
            return route.fulfill(json=dict(agent=agent, installed=True, enabled=False, registered=False, permissions={}))
        if op == "login":
            changes.append((agent,op))
            signed_in = True
            return route.fulfill(json=dict(url="https://example.invalid/login",code="SAMPLE-CODE"))
        if op in ("settings","check"):
            if op == "settings" and req.method in ("PUT","DELETE"):
                changes.append((agent,req.method))
                grants[agent] = req.method == "PUT"
                permissions[agent] = req.post_data_json if grants[agent] else {}
            enabled = grants[agent]
            return route.fulfill(json=dict(agent=agent, installed=installed or agent!="kimi", enabled=enabled, registered=enabled,
                permissions=permissions[agent], signed_in=signed_in or agent!="kimi", method="模拟账号",
                task_handoff=True, model_options=models[agent], model_preview=models[agent],
                shortcuts=[dict(id="add_todo",title="记一条待办",subtitle="示例",group="日程",scopes=["create_todo"])]))
        if op == "tasks/history" and agent!="kimi":
            return route.fulfill(json=dict(items=[]))
        if (agent, op) == ("codex", "tasks/desktop") and req.post_data_json == {"op":"status"}:
            return route.fulfill(json={"enabled":False})
        if op == "tasks" and req.method == "GET":
            return route.fulfill(json={"items":[task,failed,partial] if agent=="kimi" and sent else []})
        sent.append((agent, op, req.headers, req.post_data_json if op!="tasks" else None))
        if agent != "kimi":
            return route.fulfill(status=403,json={"detail":"未授权调用"})
        if op == "tasks/approve":
            task.update(running=False, approval=None, revision=2, phase="已拒绝", state="done",can_reply=True)
            task["chat"].append(dict(who="kimi",text="**未写入待办**"))
        elif op == "tasks/reply":
            task.update(running=True, revision=3, phase="执行中")
            task["chat"].append(dict(who="user",text=req.post_data_json["text"]))
        elif op == "tasks/interrupt":
            task.update(running=False, revision=4, phase="已停止", state="cancelled", can_reply=False)
        elif op == "tasks/history":
            return route.fulfill(json=dict(items=[saved,archived_failure]))
        elif op == "tasks/saved":
            return route.fulfill(json=next(item for item in (saved,archived_failure) if item["id"]==req.post_data_json["id"]))
        elif op == "tasks/details":
            return route.fulfill(json=next(item for item in (task,failed,partial) if item["id"]==req.post_data_json["id"]))
        elif op != "tasks":
            return route.fulfill(status=404,json={})
        return route.fulfill(json=task)

    page.route("**/*",handle)
    el = page.locator
    page.goto(ORIGIN+"/workbuddy-manager")
    expect(el("#cx-models")).to_contain_text("Codex Sample")
    el('#wb-categories [data-group="日程"]').click()
    expect(el("#wb-grid [data-wb-start=add_todo]")).to_contain_text("去开启")
    el("#wb-request").fill("提醒核对示例")
    expect(el("#kimi-install")).to_be_hidden()
    el(".ai-switch[data-agent=kimi]").click()
    el("#cx-check").click()
    expect(el("#kimi-install")).to_be_visible()
    expect(el("#kimi-test-model")).to_be_hidden()
    expect(el("#cx-login")).to_be_hidden()
    assert not installations and not changes
    el("#kimi-install").click()
    expect(el("#kimi-install")).to_be_hidden()
    assert installations == [("kimi","POST",{"authorize_connection":True})]
    assert not changes and not grants["kimi"]
    el("#cx-login").click()
    expect(el("#kimi-device-code")).to_have_text("SAMPLE-CODE")
    expect(el("#cx-auth")).to_have_attribute("href","https://example.invalid/login")
    el("#cx-check").click()
    expect(el("#cx-status")).to_contain_text("未调用模型")
    expect(el("#kimi-test-model")).to_be_hidden()
    el("#cx-access").click()
    expect(el("#kimi-device-code")).to_be_empty()
    el('[data-workbuddy-scope="create_todo"]').click()
    el("#wb-save").click()
    expect(el("#wb-send")).to_have_text("交给 Kimi")
    assert [key for key,value in permissions["kimi"].items() if value]==["create_todo"]
    assert changes==[("kimi","login"),("kimi","PUT")]
    expect(el("#wb-period")).to_have_text("本机 7 天")
    expect(el("#wb-request")).to_have_value("提醒核对示例")
    expect(el("#cx-guidance")).to_be_visible()
    expect(el("#cx-mode")).to_be_hidden()
    expect(el("#wb-public")).to_be_hidden()
    expect(el("#wb-copy-task")).to_be_hidden()
    el('#wb-categories [data-group="日程"]').click()
    el('#wb-grid [data-pin-action="add_todo"]').click()
    pinned = el('#wb-pinned [data-workspace-action="add_todo"]')
    expect(pinned).to_be_visible()
    expect(el("#cx-models")).to_contain_text("默认模型")
    el('#cx-models button[aria-label="选择模型"]').click()
    el("#cx-models .cx-option").filter(has_text="Kimi Sample").click()
    el('#cx-models button[aria-label="选择思考强度"]').click()
    el("#cx-models .cx-option").filter(has_text="高").click()
    page.set_viewport_size(dict(width=390, height=844))
    expect(el("#wb-send")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    page.set_viewport_size(dict(width=1440, height=900))
    el(".ai-switch[data-agent=codex]").click()
    expect(el("#cx-mode")).to_be_visible()
    expect(pinned).to_have_count(0)
    expect(el("#cx-models")).to_contain_text("Codex Sample")
    expect(el("#wb-period")).to_have_text("长期保留")
    el(".ai-switch[data-agent=workbuddy]").click()
    expect(el("#wb-send")).to_have_text("交给 WorkBuddy")
    expect(pinned).to_have_count(0)
    expect(el("#wb-copy-task")).to_be_visible()
    el(".ai-switch[data-agent=kimi]").click()
    expect(el("#cx-models")).to_contain_text("Kimi Sample")
    expect(el("#cx-models")).to_contain_text("思考强度 · 高")
    expect(pinned).to_be_visible()
    assert not sent
    pinned.click()
    el("#wb-send").click()
    expect(el(".cx-action")).to_contain_text("添加这条待办")
    assert sent[0][:2] == ("kimi","tasks")
    headers = sent[0][2]
    assert headers["x-stella-model"] == "kimi-code/fixture" and headers["x-stella-effort"] == "high"
    assert headers["x-stella-retention"] == "7" and "x-stella-codex-mode" not in headers
    el(".cx-action").get_by_role("button",name="拒绝").click()
    expect(el(".cx-lines strong").filter(has_text="未写入待办")).to_be_visible()
    assert not el("#wb-detail").get_by_text("在 Codex 中继续").count()
    el(".cx-reply textarea").fill("仅核对时间")
    el(".cx-reply textarea").press("Enter")
    expect(el(".cx-lines")).to_contain_text("仅核对时间")
    el(".cx-stop").click()
    expect(el("#wb-detail")).to_contain_text("已取消")
    el(".wb-task-row").filter(has_text=failed["title"]).click()
    expect(el("#wb-detail .cx-status")).to_have_text(failed["result"])
    expect(el("#wb-detail .wb-result, #wb-detail .wb-result-tools")).to_have_count(0)
    expect(el("#wb-detail")).not_to_contain_text("在 AI 增强查看")
    el(".wb-task-row").filter(has_text=partial["title"]).click()
    expect(el("#wb-detail .cx-status")).to_have_text(partial["result"])
    expect(el("#wb-detail .wb-result strong")).to_have_text("已核实部分")
    expect(el("#wb-detail .wb-result-tools")).to_have_count(1)
    expect(el("#wb-detail")).not_to_contain_text("在 AI 增强查看")
    el('.wb-nav a[href="#workbuddy-activity-title"]').click()
    el('#wb-journal-tabs button[value="saved"]').click()
    el("#wb-journal .wb-record-toggle").filter(has_text="匿名历史").click()
    expect(el(".wb-history-turns strong")).to_have_text("存档答复")
    expect(el(".wb-history-turns")).to_contain_text("Kimi")
    el("#wb-journal .wb-record-toggle").filter(has_text=failed["title"]).click()
    old = el("#wb-saved-"+archived_failure["id"])
    expect(old.locator(".cx-status")).to_contain_text("测试默认模型")
    expect(old).not_to_contain_text("重新登录")
    expect(old.locator(".wb-result, .wb-result-tools")).to_have_count(0)
    expect(old).not_to_contain_text("在 AI 增强查看")
    el(".ai-switch[data-agent=codex]").click()
    expect(el('#wb-journal')).not_to_contain_text("存档答复")
    el('.wb-nav a[href="#wb-connect-title"]').click()
    expect(el("#kimi-test-model")).to_be_hidden()
    el(".ai-switch[data-agent=kimi]").click()
    el('.wb-nav a[href="#wb-connect-title"]').click()
    el("#cx-check").click()
    expect(el("#cx-status")).to_contain_text("未调用模型")
    expect(el("#kimi-test-note")).to_contain_text("额度")
    assert not probes
    el("#kimi-test-model").click()
    expect(el("#kimi-test-result")).to_contain_text("当前订阅")
    expect(el("#cx-start")).to_be_visible()
    assert grants["kimi"] and probes == [("kimi","POST",{"test_model":True})]
    page.set_viewport_size(dict(width=390, height=844))
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    el("#kimi-test-model").click()
    expect(el("#kimi-test-result")).to_contain_text("测试通过")
    assert len(probes) == 2
    page.set_viewport_size(dict(width=1440, height=900))
    el("#workbuddy-revoke").click()
    el("#wb-revoke-confirm").click()
    expect(el("#workbuddy-revoke")).to_be_hidden()
    expect(el("#kimi-test-model")).to_be_hidden()
    expect(el("#kimi-test-result")).to_be_empty()
    assert changes==[("kimi","login"),("kimi","PUT"),("kimi","DELETE")]
    assert sorted(page.evaluate("StellaTaskCenter.connected"))==["codex","workbuddy"]
    assert all(a=="kimi" for a,_,_,_ in sent), sent
    assert next(post for _,op,_,post in sent if op=="tasks/approve")==dict(id=task["id"],key="example",allow=False)
    assert not errors, errors


if __name__ == "__main__":
    assert os.getenv("STELLA_RUN_BROWSER_TESTS") == "1"
    engine = os.getenv("WB_ENGINE","chromium")
    assert engine in ("chromium","webkit")
    executable = os.getenv("STELLA_TEST_BROWSER_PATH") if engine == "webkit" else None
    if executable:
        assert Path(executable).resolve().name == "pw_run.sh"
    with sync_playwright() as pw, getattr(pw,engine).launch(headless=True,executable_path=executable) as browser:
        check(browser.new_page(reduced_motion="reduce",service_workers="block"))
    print(engine, "Kimi agent switching, independent model and permissions, approval, replies, stop and history OK")
