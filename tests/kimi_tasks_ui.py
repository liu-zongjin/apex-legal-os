"""Opt-in task center exercise. Every browser request is fulfilled by a fictional fixture."""
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


FRONT = Path(__file__).resolve().parents[1] / "frontend"
ORIGIN = "http://127.0.0.1:17753"


def check_sticky_history(page, first, second):
    """Two open conversations must hand off the entire heading at the viewport edge."""
    def scroll_inside(toggle):
        toggle.evaluate("""b=>{
          const body=document.getElementById(b.getAttribute('aria-controls'));
          window.scrollBy(0,body.getBoundingClientRect().top+260);
        }""")
        page.evaluate("new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))")
        header=toggle.locator("..")
        assert abs(header.bounding_box()["y"]) <= 1, header.bounding_box()
        action=toggle.locator(".wb-row-action")
        expect(action).to_have_text("收起")
        assert action.evaluate("""a=>{
          const r=a.getBoundingClientRect();
          return a.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));
        }""")
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")

    for width,height,scheme in [(1440,900,"light"),(390,844,"dark")]:
        page.set_viewport_size(dict(width=width,height=height))
        page.emulate_media(color_scheme=scheme)
        for toggle in (first,second):
            toggle.locator(".wb-row-body").click()
            expect(toggle).to_have_attribute("aria-expanded","true")
        scroll_inside(first)
        first.locator("..").locator(".wb-edit-draft").click(trial=True)
        if capture:=os.getenv("STELLA_UI_CAPTURE"):
            page.screenshot(path=Path(capture)/f"history-sticky-{os.getenv('WB_ENGINE')}-{width}.png")
        scroll_inside(second)
        assert first.evaluate("b=>b.parentElement.getBoundingClientRect().bottom<=1")
        second.locator(".wb-row-action").click()
        expect(second).to_have_attribute("aria-expanded","false")
        assert abs(second.bounding_box()["y"]) <= 1, second.bounding_box()
        scroll_inside(first)
        first.press("Enter")
        expect(first).to_have_attribute("aria-expanded","false")
        assert abs(first.bounding_box()["y"]) <= 1, first.bounding_box()
    page.emulate_media(color_scheme="light")
    page.set_viewport_size(dict(width=1440,height=900))
    page.evaluate("window.scrollTo(0,0)")


def check_journal(page, saved):
    """A live prefix must not shift the archive offset, focus, or saved actions."""
    live = [dict(id=f"WB{i:016x}", kind="custom", title=f"任务 {i}", state="done", remaining=300,
                 created_at="2099-01-02T10:00:00") for i in range(3)]
    copies = [dict(saved, id=f"{i:032x}"*2, record_id=f"{i:032x}", title=f"已保存 {i}",
                   can_followup=True, has_chat=True, star=False) for i in range(38)]
    for copy in copies[1:3]:
        copy["chat"]=[dict(who="user",text="请核对各项材料"),
                      dict(who="kimi",text="\n\n".join(f"第 {i} 项材料的核对结果。" for i in range(45)))]
    copies[1].update(title="示例工程建设有限公司与示例材料供应有限公司买卖合同纠纷案",has_draft=True)
    fail = 0
    delayed = []
    def route_journal(route):
        req = route.request
        op = urlsplit(req.url).path.split("/")[-1]
        if op == "tasks" and req.headers.get("x-stella-history"):
            return route.fulfill(json={"items":live})
        if op == "history":
            if fail:
                return route.fulfill(status=fail,json={"detail":"模拟更新失败"})
            i=req.post_data_json["offset"]
            return route.fulfill(json={"items":copies[i:i+20],"next_offset":i+20 if i+20<len(copies) else None})
        if op == "saved":
            if req.post_data_json["id"]==copies[19]["id"]:
                return delayed.append(route)
            return route.fulfill(json=next(c for c in copies if c["id"]==req.post_data_json["id"]))
        return route.fallback()

    pattern=ORIGIN+"/api/kimi/tasks**"
    page.route(pattern, route_journal)
    el=page.locator
    rows=el("#wb-journal > .wb-journal-item > .wb-saved-row > .wb-record-toggle")
    # A newer local conversation wins over the live prefix on Quick. Both are
    # still available in history, with the original archive offsets.
    copies[0]["created_at"]="2099-01-03T10:00:00"
    el("#workbuddy-refresh").click()
    expect(rows).to_have_count(1)
    expect(rows).to_have_attribute("data-id",copies[0]["id"])
    expect(el("#workbuddy-next")).to_be_hidden()
    # Old records have no marker. A later delivery after clarification has one.
    copies[0].update(drafting=True,draft_temporary=True,chat=[
        dict(who="kimi",text="初次答复"),dict(who="user",text="补充要求"),
        dict(who="kimi",text="补充答复"),dict(who="user",text="后续追问")])
    for turn, previous, following in [(0,"初次答复","补充要求"),(1,"补充答复","后续追问")]:
        if turn:
            copies[0]["draft_turn"]=turn
        rows.click()
        output=el('#wb-journal .cx-turn-output')
        expect(output).to_have_attribute("data-turn",str(turn))
        before,after=output.evaluate("s=>[s.previousElementSibling.textContent,s.nextElementSibling.textContent]")
        assert previous in before and after==following
        rows.click()
    el("#wb-all-conversations").click()
    expect(rows).to_have_count(20)
    check_sticky_history(page,rows.nth(4),rows.nth(5))
    seen=[]
    for count in (20,20,1):
        expect(rows).to_have_count(count)
        seen.extend(rows.evaluate_all("rows=>rows.map(r=>r.dataset.id)"))
        if count==20:
            el("#workbuddy-next").click()
    assert seen==[row["id"] for row in live+copies]
    el("#workbuddy-previous").click()
    expect(rows).to_have_count(20)
    el('.wb-nav a[href="#wb-quick-title"]').click()
    expect(rows).to_have_count(1)
    expect(rows).to_have_attribute("data-id",copies[0]["id"])
    el('.wb-nav a[href="#workbuddy-activity-title"]').click()
    expect(rows.first).to_have_attribute("data-id",copies[17]["id"])
    # The user may start a new search before a previous conversation is ready.
    with page.expect_request("**/api/kimi/tasks/saved"):
        rows.nth(2).locator(".wb-row-action").click()
    el("#wb-history-search").focus()
    delayed.pop().fulfill(json=copies[19])
    expect(rows.nth(2)).to_have_attribute("aria-expanded","true")
    expect(el("#wb-history-search")).to_be_focused()
    rows.nth(2).click()
    rows.first.locator(".wb-row-action").click()
    reply=el("#wb-journal .wb-history-reply textarea")
    expect(reply).to_be_focused()
    reply.fill("尚未发送的模拟追问")
    reply.evaluate("e=>e.setSelectionRange(1,4)")
    el("#wb-quick").dispatch_event("apex:workbuddy-activity", {"bubbles":True})
    expect(reply).to_be_focused()
    copies[18]["star"]=True
    def update():
        with page.expect_response("**/api/kimi/tasks/history"):
            page.evaluate("StellaWorkBuddy.workspace.liveChanged()")
    update()
    expect(rows.nth(1)).to_contain_text("★")
    expect(reply).to_be_focused()
    fail=503
    update()
    expect(el("#workbuddy-activity-message")).to_contain_text("模拟更新失败")
    expect(reply).to_be_focused()
    expect(reply).to_have_value("尚未发送的模拟追问")
    fail=0
    update()
    expect(el("#workbuddy-activity-message")).to_be_empty()
    assert reply.evaluate("e=>[e.selectionStart,e.selectionEnd]")==[1,4]
    el("#wb-log").click()
    el("#wb-log-back").click()
    expect(rows.first).to_have_attribute("data-id",copies[17]["id"])
    rows.first.click()
    expect(reply).to_have_value("尚未发送的模拟追问")
    el(".ai-switch[data-agent=codex]").click()
    expect(el("#wb-confirm-switch")).to_be_visible()
    page.keyboard.press("Escape")
    expect(el("#wb-confirm-switch")).to_be_hidden()
    expect(reply).to_have_value("尚未发送的模拟追问")
    reply.fill("")
    fail=403
    update()
    expect(el("#workbuddy-activity-message")).to_contain_text("模拟更新失败")
    expect(rows).to_have_count(0)
    page.unroute(pattern,route_journal)
    el("#workbuddy-refresh").click()
    expect(rows).to_have_count(2)
    el('.wb-nav a[href="#wb-quick-title"]').click()
    expect(rows).to_have_count(1)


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

    queries=[]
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
        if path == "/api/case-manager/case-lookup":
            return route.fulfill(json={"items":[{"id":7,"title":"示例交付纠纷","current_stage":"一审"}]})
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
        if op == "activity":
            return route.fulfill(json={"items":[]})
        if op == "tasks/search":
            assert req.headers.get("x-stella-history")=="1"
            return route.fulfill(json={"items":[]})
        if op == "tasks/history":
            data=req.post_data_json
            if data.get("case_id") or data.get("query"):
                queries.append((agent,data))
                rows=[dict(saved,id="1"*64,title="交付记录",brief="按期交付",has_draft=True)] if agent=="codex" else []
                return route.fulfill(json=dict(items=rows))
            return route.fulfill(json=dict(items=[saved,archived_failure] if agent=="kimi" and not data["offset"] else []))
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
    el("#wb-all-conversations").click()
    el("#wb-history-case").click()
    el("#wb-history-case-menu [data-case-index]").first.click()
    search=el("#wb-history-search")
    search.fill("按期交付")
    search.press("Enter")
    el("#wb-history-filter").click()
    el("#wb-documents").click()
    el("#wb-history-filter").click()
    other=el("#wb-matches button").filter(has_text="Codex · 1 条")
    expect(other).to_be_visible()
    expect(el("#wb-journal")).not_to_contain_text("交付记录")
    assert not sent and all(a in ("kimi","codex","workbuddy") for a,_ in queries)
    assert any(a=="codex" and q.get("query")=="按期交付" and q["case_id"]==7 and q.get("has_draft") for a,q in queries)
    other.click()
    expect(el("#wb-journal")).to_contain_text("交付记录")
    expect(el("#wb-history-case")).to_contain_text("示例交付纠纷")
    expect(search).to_have_value("按期交付")
    expect(el("#wb-applied")).to_contain_text("有文稿")
    expect(el("#wb-journal .wb-edit-draft")).to_have_count(1)
    el('.wb-nav a[href="#wb-quick-title"]').click()
    expect(el("#workbuddy-activity-message")).to_contain_text("还没有任务")
    expect(el("#wb-applied")).to_be_hidden()
    expect(search).to_be_hidden()
    el('.wb-nav a[href="#workbuddy-activity-title"]').click()
    expect(search).to_have_value("按期交付")
    expect(el("#wb-history-case")).to_contain_text("示例交付纠纷")
    expect(el("#wb-journal .wb-edit-draft")).to_have_count(1)
    el(".ai-switch[data-agent=kimi]").click()
    expect(search).to_have_value("")
    el('.wb-nav a[href="#wb-quick-title"]').click()
    assert not sent
    check_journal(page, saved)
    assert not sent, sent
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
    el("#wb-all-conversations").click()
    el(".wb-task-row").filter(has_text=failed["title"]).click()
    expect(el("#wb-detail .cx-status")).to_have_text(failed["result"])
    expect(el("#wb-detail .wb-result, #wb-detail .wb-result-tools")).to_have_count(0)
    expect(el("#wb-detail")).not_to_contain_text("在 AI 增强查看")
    el("#wb-detail .wb-history-back").click()
    el(".wb-task-row").filter(has_text=partial["title"]).click()
    expect(el("#wb-detail .cx-status")).to_have_text(partial["result"])
    expect(el("#wb-detail .wb-result strong")).to_have_text("已核实部分")
    expect(el("#wb-detail .wb-result-tools")).to_have_count(1)
    expect(el("#wb-detail")).not_to_contain_text("在 AI 增强查看")
    el('.wb-nav a[href="#workbuddy-activity-title"]').click()
    el("#wb-history-filter").click()
    el("#wb-saved-only").click()
    el("#wb-history-filter").click()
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
