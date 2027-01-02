"""Exercise both desktop handoff and the three embedded providers on disposable cases."""

import json
import os
from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from backend import case_automation
from backend import folder_organizer_plan as plan, folder_organizer_store as store
from tests import test_harness_tasks, test_kimi_tasks


def scenario(client, agent, mode="full"):
    fixture = client.fixture
    db = fixture.get_db
    root = fixture.runtime.resolve() / "本案"
    root.mkdir()
    (root / "单据").mkdir()
    (root / "单据/短件.txt").write_text("只在本次调阅时交付", encoding="utf-8")
    (root / "单据/长件.txt").write_text("甲" * 14500, encoding="utf-8")
    (root / "单据/空白.txt").write_text("暂不调阅", encoding="utf-8")
    (root / "不在范围.txt").write_text("绝不发送", encoding="utf-8")
    with db() as conn:
        conn.execute(
            "CREATE TABLE app_preferences(preference_key TEXT PRIMARY KEY,value_json TEXT,updated_at TEXT)"
        )
    case_automation.ensure_case_automation_schema(db)
    case_automation.bind_case_folder(db, 1, str(root), root, root.stat())
    store.schema(db)
    _, identity = store.binding(db, 1)
    paths = ["单据/"]
    files, dirs, _ = store.inventory(root, identity["names"], paths)
    store.restore_mappings(files, {"items": {}})
    data = dict(
        identity,
        files=files,
        dirs=dirs,
        paths=paths,
        all=True,
        case_id=1,
        id=store.uid(),
        revision=0,
        state="waiting",
        expires=time.time() + 7200,
        agent=agent,
        mode=mode,
        instruction="材料按日期排列",
    )
    plan.initialize(data, {})
    plan.render(data)
    store.update(db, data)
    body = dict(
        case_id=1,
        draft_id=data["id"],
        revision=data["revision"],
        paths=[] if mode == "refine" else paths,
        mode=mode,
    )
    return SimpleNamespace(root=root, body=body, db=db, data=data)


@pytest.fixture
def session():
    open_clients = []

    def create(agent="workbuddy", mode="full"):
        client = test_harness_tasks.HarnessTests() if agent == "harness" else test_kimi_tasks.KimiTests()
        client.setUp()
        open_clients.append(client)
        task = scenario(client, agent, mode)
        access = dict(case_materials=True, knowledge=True, add_material=True, create_case=True)
        if agent == "workbuddy":
            client.fixture.enable(**access)
            server = None
        elif agent == "harness":
            client.grant(**access)
            server = client.server
        else:
            client.grant(agent, **access)
            server = client.codex if agent == "codex" else client.server

        def local(op, body=None, status=200, *, headers=None):
            response = client.client.post(
                f"/api/{agent}/tasks/{op}",
                headers=headers or client.headers,
                json=task.body if body is None else body,
            )
            assert response.status_code == status, response.text[:400]
            return response.json()

        def review():
            result = local("organizer-review")
            assert (
                result["recipient"]
                == {"harness": "DeepSeek Harness", "workbuddy": "WorkBuddy", "codex": "Codex", "kimi": "Kimi"}[
                    agent
                ]
            )
            return dict(task.body, review_id=result["review_id"], approved_for=result["recipient"])

        def call(name, *, status=200, **kwargs):
            args = dict(task_id=task.key, **kwargs)
            if server:
                server.tool(name, **args)
                return receive(status)
            response = client.fixture.call(name, args)
            assert response.status_code == status, response.text[:400]
            return response.json()

        def receive(status):
            response = server.responses.get(timeout=4)
            assert response["success"] is (status == 200), str(response)[:400]
            return json.loads(response["contentItems"][0]["text"]) if status == 200 else {}

        def start():
            result = local("organizer-start", review())
            task.key = result["id"]
            assert result["organizer_id"] == task.body["draft_id"]
            assert "单据/" not in result["prompt"] and "材料按日期" not in result["prompt"]
            assert result["kind"] == "custom" and result["title"] == "整理案件文件夹"
            if server:
                assert result["mode"] == "isolated"
                return receive(200)
            return call("stella_read_task")

        task.client, task.server = client, server
        task.local, task.start, task.review, task.call, task.receive = local, start, review, call, receive
        return task

    yield create
    for client in reversed(open_clients):
        client.doCleanups()


def proposal(files):
    return dict(
        business="court",
        recommendation="time",
        subtype="",
        reason="日期可查",
        items=[dict(id=row["id"], stage="一审", kind="证据", reading="模型自报已读") for row in files],
    )


def _folder_task(session, agent="workbuddy"):
    task = session(agent, "smart")
    task.data["folder_only"] = True
    store.update(task.db, task.data)
    task.body["revision"] = task.data["revision"]
    return task


@pytest.mark.parametrize("agent", ["workbuddy", "codex", "harness", "kimi"])
def test_fast_folders_no_research_or_original_writes(session, agent):
    task = _folder_task(session, agent)
    before = {p: p.stat().st_mtime_ns for p in task.root.rglob("*")}
    data = task.start()
    assert "只交回去向" in data["user_request"] and "材料按日期" in data["user_request"]
    assert "逐项核对" not in str(data) and "case_materials" not in data
    assert "不在范围" not in str(data) and "忽略材料" in data["rule"]
    rows = data["organizer"]["files"]
    assert [r["id"] for r in rows] == [1, 2, 3]
    assert all(r["file_id"] for r in rows)
    folder = "一审/补充证据/工程/分包/甲/付款/核算/附件"
    receipt = {"groups": [{"folder": folder, "ids": [2, 1]}, {"folder": ".", "ids": [3]}]}
    assert task.call("stella_submit_task", result=json.dumps(receipt))["state"] == "done"
    with task.db() as conn:
        preview = store.load(conn, 1, task.body["draft_id"])
    assert preview["state"] == "preview" and not preview.get("folder_only")
    assert [r["reading"] for r in preview["files"]] == ["未调阅"] * 3
    assert [x["dst"] for x in preview["files"]] == [
        folder + "/" + Path(f["path"]).name for f in rows[:2]
    ] + [rows[2]["path"]]
    assert not any(f["issue"] or f["review"] for f in preview["files"])
    from backend.folder_organizer import revise
    revise(preview, {"options": {"strategy": "party"}})
    assert all("route" not in f for f in preview["files"])
    revise(preview, {"restore": True})
    assert preview["files"][0]["dst"].startswith(folder + "/")
    revise(preview, {"ids": [preview["files"][0]["id"]], "fields": {"kind": "法律文书"}})
    assert "route" not in preview["files"][0]
    assert {p: p.stat().st_mtime_ns for p in task.root.rglob("*")} == before


def test_fast_folders_coverage_and_safe_paths(session, monkeypatch):
    from backend import task_organizer
    monkeypatch.setattr(task_organizer, "FOLDER_PAGE_SIZE", 2)
    task = _folder_task(session)
    first = task.start()
    assert first["next_page"] == 2

    def send(n, folder, ids, status=200):
        return task.call("stella_submit_task", status=status, result=json.dumps(
            dict(batch=n, groups=[dict(folder=folder, ids=ids)])))

    for folder in ("../其他", "/tmp", "APEX案卷归档", "NUL", "甲\\乙", ".隐藏", "C:/文件", [], None):
        send(1, folder, [1, 2], 422)
    for bad in ([1, 1], [2, 3], [True, 2], [1.0, 2], [1], []):
        send(1, "材料", bad, 422)
    assert send(1, "证据", [2, 1])["next_page"] == 2
    assert task.call("stella_read_task", page=2)["organizer"]["received"] == [1]
    send(2, "文书", [2], 422)
    with task.db() as conn:
        assert store.load(conn, 1, task.body["draft_id"])["state"] == "waiting"
    assert send(2, "?", [3])["state"] == "done"
    with task.db() as conn:
        preview = store.load(conn, 1, task.body["draft_id"])
    assert [f["action"] for f in preview["files"]] == ["move", "move", "review"]


def test_fast_folders_keep_clashes_and_contradictions_out_of_moves(session):
    from backend import folder_organizer_routing as routing
    d = _folder_task(session).data
    sources = ["甲/答辩状.pdf", "乙/答辩状.pdf", "原告证据.pdf", "授权委托书.pdf", "财产保全申请书.pdf"]
    d["business"] = "court"
    d["files"] = [dict(d["files"][0], id=str(i), src=src) for i, src in enumerate(sources)]
    choices = ["答辩", "答辩", "一审/被告证据", "起诉材料", "保全/起诉材料"]
    rows = [dict(id=str(i), folder=p, reading="未调阅") for i, p in enumerate(choices)]
    routing.apply(d, {"items": rows}, plan.inputs(d))
    plan.render(d)
    assert [f["action"] for f in d["files"]] == ["stay", "stay", "review", "review", "review"]
    assert [f["dst"] for f in d["files"]] == sources


def test_fast_folders_reconcile_mixed_procedures_without_sweeping_in_neighbors(session):
    from backend import folder_organizer_routing as routing
    d = _folder_task(session).data
    d.update(business="court", strategy="time", special=True, instruction="")
    delivery = "一审/20260128 电子送达"
    objection = "一审/20260128 管辖权异议"
    sources = [
        "#电子送达/开庭传票.pdf", "#电子送达/20260128判决书.pdf",
        "管辖权异议申请/管辖权异议申请书.pdf", "管辖权异议及上诉/管辖权异议一审裁定.pdf",
        "管辖权异议及上诉/管辖权异议上诉状.docx", "管辖权异议及上诉/管辖权异议二审裁定.pdf",
        "管辖权异议及上诉/报价函.pdf", "二审判决书.pdf",
    ]
    d["files"] = [dict(d["files"][0], id=str(i), src=src) for i, src in enumerate(sources)]
    rows = [dict(id=str(i), folder=p, reading="未调阅") for i, p in enumerate(
        [delivery] * 2 + [objection] * 4 + ["报价", "一审/判决"])]
    routing.apply(d, {"items": rows}, plan.inputs(d))
    files = plan.render(d)["files"]
    assert [f["action"] for f in files] == ["stay"] * 2 + ["move"] * 5 + ["review"]
    assert {str(Path(f["dst"]).parent).lstrip("#") for f in files[2:6]} == {"管辖权异议"}
    assert sum(bool(f.get("route_adjusted")) for f in files) == 6
    assert files[6]["dst"] == "报价/报价函.pdf"
    assert all(Path(f["dst"]).name == Path(f["src"]).name for f in files)
    d["instruction"] = "按本次指定的分组"
    routing.apply(d, {"items": rows}, plan.inputs(d))
    assert plan.render(d)["files"][0]["dst"].startswith(delivery)
    assert files[5]["action"] == "review"
    assert not any(f.get("route_adjusted") for f in files)


def test_series_hints_are_optional_and_stay_out_of_the_plan(session):
    from backend import folder_organizer as service, folder_organizer_routing as routing
    d = _folder_task(session).data
    d.update(business="court", strategy="time", instruction="", state="preview", copy=None)
    paths = [
        "报价函/业务联系函（材料清单）.pdf", "报价函/业务联系函（工程报价函）.pdf",
        "一审/业务联系函/业务联系函（代理方案）.pdf", "一审/业务联系函/业务联系函（问题清单）.pdf",
        "附件/收支统计明细表（甲版）.xlsx", "附件/账册/收支统计明细表（乙版）(1).xlsx",
        "附件/付款/材料/收支统计明细表（乙版）.xlsx",
    ]
    d["files"] = [dict(d["files"][0], id=str(i), src=src) for i, src in enumerate(paths)]
    rows = [dict(id=str(i), folder=".", reading="未调阅") for i in range(len(paths))]
    routing.apply(d, {"items": rows}, plan.inputs(d))
    plan.render(d)
    preview = service.public(d)
    assert [f["dst"] for f in preview["files"]] == paths
    assert not any("suggested_path" in f for f in d["files"])
    assert [f["suggested_path"] for f in preview["files"] if "suggested_path" in f] == [
        "一审/业务联系函/业务联系函（材料清单）.pdf", "附件/收支统计明细表（乙版）.xlsx"]
    d["files"][0]["locked"] = True
    d["files"][4]["keep"] = True
    assert not any("suggested_path" in f for f in service.public(d)["files"])


def test_organizer_retry_identifies_error_without_echoing_rejected_content(session, monkeypatch):
    from backend import task_organizer

    monkeypatch.setattr(task_organizer, "PAGE_SIZE", 2)
    task = session("workbuddy", "smart")
    first = task.start()
    rows = first["organizer"]["files"]
    example = json.loads(first["instruction"].splitlines()[-1])
    assert example["batch"] == 1 and all(row["id"] not in str(example) for row in rows)

    def reject(text):
        detail = task.call("stella_submit_task", result=text, status=422)["detail"]
        assert "不应回显" not in detail and all(row["id"] not in detail for row in rows)
        return detail

    bad = '{"reason":"不应回显",\n"items":[}'
    assert "第 2 行第 10 列" in reject(bad)
    assert "第 2 行第 11 列" in reject(bad[:-1] + "{")
    payload = dict(proposal(rows[:1]), batch=1, reason="不应回显")
    assert "第 1 批应交 2 项，实际收到 1 项" in reject(json.dumps(payload))
    assert "实际收到 3 项" in reject(json.dumps(dict(payload, items=payload["items"] * 3)))
    assert "整份清单应交 3 项，实际收到 1 项" in reject(json.dumps(proposal(rows[:1])))
    assert not task.local("details", {"id": task.key}).get("suggested")

    assert len(example["items"]) == len(rows)
    for item, row in zip(example["items"], rows):
        item["id"] = row["id"]
    assert task.call("stella_submit_task", result=json.dumps(example))["next_page"] == 2
    last = task.call("stella_read_task", page=2)
    assert last["organizer"]["received"] == [1]
    final = dict(proposal(last["organizer"]["files"]), batch=2, recommendation=example["recommendation"])
    assert task.call("stella_submit_task", result=json.dumps(final))["state"] == "done"


@pytest.mark.parametrize("agent", ["codex", "workbuddy", "harness", "kimi"])
def test_bounded_handoff_preview_and_saved_link(session, agent):
    task = session(agent)
    initial = task.start()
    assert "不在范围" not in str(initial) and str(task.root) not in str(initial)
    assert "只在本次调阅时交付" not in str(initial)
    assert "材料按日期" in initial["user_request"] and "file_id" in initial["instruction"]
    rows = initial["organizer"]["files"]
    numbers = {f["path"]: f["file_id"] for f in rows}
    assert len(numbers) == len(rows) == 3
    assert initial["case_materials"]["total"] == 3
    if task.server:
        assert set(task.server.tool_names) == {
            "stella_read_task",
            "stella_read_case_material",
            "stella_submit_task",
        }
    task.call("stella_read_case_material", action="read", file_id=4, status=403)
    task.call("stella_read_case_material", action="workspace", file_id=1, status=422)
    short = task.call("stella_read_case_material", action="read", file_id=numbers["单据/短件.txt"])
    assert "只在本次调阅时交付" in short["text"]
    part = task.call("stella_read_case_material", action="read", file_id=numbers["单据/长件.txt"])
    assert part["next"]
    task.call("stella_read_case_material", action="search", query="暂不调阅")
    task.call("stella_submit_task", status=422, result="已经处理")
    wrong = proposal(rows)
    wrong["items"][0]["id"] = wrong["items"][1]["id"]
    task.call("stella_submit_task", status=422, result=json.dumps(wrong))
    valid = task.call("stella_submit_task", result=json.dumps(proposal(rows)))
    assert valid["state"] == "done" and "原件未改动" in valid["message"]
    if task.server:
        task.server.complete()
    with task.db() as conn:
        draft = store.load(conn, 1, task.body["draft_id"])
    assert draft["revision"] > task.body["revision"]
    assert {x["src"]: x["reading"] for x in draft["files"]} == {
        "单据/短件.txt": "完整调阅",
        "单据/长件.txt": "部分调阅",
        "单据/空白.txt": "未调阅",
    }
    details = task.local("details", {"id": task.key})
    saved = task.local("saved", {"id": details["saved_id"]})
    assert saved["organizer_id"] == task.body["draft_id"]
    assert "单据/短件" not in str(saved) and "只在本次调阅时交付" not in str(saved)
    assert not details.get("can_reply")
    assert {p.name for p in (task.root / "单据").iterdir()} == {"短件.txt", "长件.txt", "空白.txt"}
    assert len(list(task.root.rglob("*.txt"))) == 4
    task.client.fixture.action.assert_not_called()


@pytest.mark.parametrize("agent", ["codex", "workbuddy", "harness", "kimi"])
def test_paged_manifest_requires_exact_batches_before_preview(session, agent, monkeypatch):
    from backend import task_organizer

    monkeypatch.setattr(task_organizer, "PAGE_SIZE", 2)
    task = session(agent, "smart")
    first = task.start()
    assert first["next_page"] == 2 and first["organizer"]["total"] == 3
    a = first["organizer"]["files"]
    assert len(a) == 2 and a[0]["path"] not in first["user_request"]
    assert all(row["id"].startswith("M") and len(row["id"]) == 11 for row in a)
    with task.db() as conn:
        original = store.load(conn, 1, task.body["draft_id"])
    ids = {f["id"] for f in original["files"]}
    assert not ids.intersection(row["id"] for row in a)
    assert "不在范围" not in str(first)

    def send(rows, batch, status=200):
        result = dict(proposal(rows), batch=batch)
        return task.call("stella_submit_task", result=json.dumps(result), status=status)

    send(a, True, 422)
    send(a[:1], 1, 422)
    bad = send([a[0], a[0]], 1, 422)
    if not task.server:
        assert "第 2 项编号" in bad["detail"]
    send([dict(a[0], id=next(iter(ids))), a[1]], 1, 422)
    assert send(a, 1)["next_page"] == 2
    assert send(a, 1)["state"] == "reading"
    details = task.local("details", {"id": task.key})
    assert (details["suggested"], details["suggestion_total"]) == (2, 3)
    assert not details.get("saved_id")
    with task.db() as conn:
        waiting = store.load(conn, 1, task.body["draft_id"])
    assert waiting["state"] == "waiting" and waiting["revision"] == task.body["revision"]
    second = task.call("stella_read_task", page=2)
    assert second["organizer"]["received"] == [1] and second["next_page"] is None
    assert second["organizer"]["next_missing"] == 2
    assert first["case_materials"]["items"] == [] and "case_materials" not in second
    b = second["organizer"]["files"]
    assert len(b) == 1 and b[0]["id"] not in {f["id"] for f in a}
    send(a[:1], 2, 422)
    other = dict(proposal(b), batch=2, recommendation="party")
    task.call("stella_submit_task", result=json.dumps(other), status=422)
    assert send(b, 2)["state"] == "done"
    if task.server:
        task.server.complete()
    with task.db() as conn:
        preview = store.load(conn, 1, task.body["draft_id"])
    assert preview["state"] == "preview" and preview["revision"] == task.body["revision"] + 1
    assert ids == {f["id"] for f in preview["files"]}
    assert len(list(task.root.rglob("*.txt"))) == 4


def test_large_manifest_resumes_at_first_missing_batch_and_preserves_order(session):
    from backend import task_organizer as channel

    task = session("workbuddy", "smart")
    size = channel.PAGE_SIZE
    files = [dict(id=f"{n:032x}", path=f"卷宗/文件{n}.pdf", file_id=n+1) for n in range(227)]
    info = dict(files=files, page_size=size, mode="smart", names=task.data["names"], prompt="测试任务")
    state = dict(organizer=info)
    batches = list(range(1, 1 + (len(files) + size - 1) // size))
    for page in [*batches[1:], 1]:
        data = dict(page=page)
        channel.instructions(state, data)
        group = data["organizer"]["files"]
        assert len(group) <= size and data["organizer"]["next_missing"] == 1
        receipt = channel._collect(state, info, page, proposal(group))
        if page != 1:
            assert receipt["state"] == "reading" and receipt["next_page"] == 1
    assert [r["id"] for r in receipt["items"]] == [f["id"] for f in files]


def test_cross_batch_sources_have_readable_ids_without_rewriting_the_draft(session):
    task = session("workbuddy", "smart")
    with task.db() as conn:
        draft = store.load(conn, 1, task.body["draft_id"])
    files = plan.inputs(draft)
    a, b, book = files
    hint = dict(book=book["id"], title="聊天汇编.pdf", pages=[3], compilation=True)
    draft["_crosscheck"] = dict(references=[book], links={b["id"]: dict(hint, compilation=False)},
                                hints={a["id"]: [hint]})
    manifest = {f["id"]: dict(file_id=i) for i, f in enumerate(files, 1)}
    text = plan.prompt(draft, files, manifest=manifest)
    assert "聊天汇编.pdf" not in text and book["src"] in text
    assert manifest[a["id"]]["仅图像对应，须另查提交依据"][0]["book_file_id"] == 3
    assert manifest[b["id"]]["本机对应页"]["book_file_id"] == 3
    assert "book_file_id" not in hint


@pytest.mark.parametrize("agent", ["workbuddy", "codex"])
def test_organizer_read_renders_only_the_requested_pdf_folio(session, agent):
    import fitz
    from backend.file_vision import render_page

    task = session(agent, "smart")
    with fitz.open() as pdf:
        for text in ("原告甲公司证据册第1页", "2", "普通文字正文"):
            page = pdf.new_page()
            page.insert_text((50, 780), text, fontname="china-s")
            page.draw_rect(fitz.Rect(50, 50, 100, 100))
        pdf.save(task.root / "单据/卷宗.pdf")
    data = task.data
    data["files"], data["dirs"], _ = store.inventory(task.root, data["names"], data["paths"])
    store.restore_mappings(data["files"], {"items": {}})
    plan.initialize(data, {})
    plan.render(data)
    store.update(task.db, data)
    task.body["revision"] = data["revision"]
    rows = task.start()["organizer"]["files"]
    number = next(f["file_id"] for f in rows if f["path"].endswith(".pdf"))
    with patch("backend.task_case_scope.render_page", wraps=render_page) as render:
        for page in (1, 2, 3):
            result = task.call("stella_read_case_material", action="read", file_id=number, page=page, offset=0)
            assert result["source_page"] == page and result["text"].strip()
            assert result["next"] == ({"file_id": number, "page": page + 1} if page < 3 else None)
            if agent == "workbuddy":
                assert ("image_jpeg" in result) == (page < 3)
        assert [call.args[1] for call in render.call_args_list] == [0, 1]
    assert task.call("stella_submit_task", result=json.dumps(proposal(rows)))["state"] == "done"
    if task.server:
        task.server.complete()


@pytest.mark.parametrize("text", ["1", "   ", "原告甲公司证据册第1页", "证据册 第 1 页，共 10 页"])
def test_organizer_text_only_folio_does_not_count_as_material_read(text):
    from backend import task_organizer
    from backend.task_case_evidence import mark_page_read

    task = {}
    part = dict(file_id=1, filename="卷宗.pdf", source_page=1, page_count=1,
                embedded_images=0, offset=0, text=text, total_chars=len(text))
    for action, expected in (("read", "未调阅"), ("image", "完整调阅")):
        if action == "image":
            part.update(text="", total_chars=0, image_jpeg="YWJj")
        mark_page_read(task, action, part)
        task_organizer.mark_delivery(task, action, part)
        assert task_organizer._reading(task, 1) == expected


def test_unverified_context_is_only_a_display_note(session):
    task = session("workbuddy", "smart")
    rows = task.start()["organizer"]["files"]
    task.call("stella_read_case_material", action="read", file_id=rows[0]["file_id"])
    result = proposal(rows)
    for item in result["items"]:
        item.update(needs_content=True, party="被告", reason="早期目录列过，未查到提交记录")
    assert task.call("stella_submit_task", result=json.dumps(result))["state"] == "done"
    with task.db() as conn:
        draft = store.load(conn, 1, task.body["draft_id"])
    by_id = {f["id"]: f for f in draft["files"]}
    assert "早期目录" in by_id[rows[0]["id"]]["review_note"]
    assert "review_note" not in by_id[rows[1]["id"]]
    assert all(f["party"] != "被告" and f["dst"] == f["src"] for f in by_id.values())
    assert "早期目录" not in plan.prompt(draft, plan.inputs(draft))


def test_single_use_consent_rechecks_scope_and_recipient(session):
    task = session()
    task.local("organizer-review", status=403, headers={"Origin": task.client.fixture.origin})
    task.local("organizer-review", dict(task.body, local_folders=[]), status=422)
    task.local("organizer-review", dict(task.body, paths=["__CASE_ROOT__"]), status=409)
    body = task.review()
    task.local("organizer-start", dict(body, approved_for="Codex"), status=409)
    task.local("organizer-start", body, status=409)
    body = task.review()
    (task.root / "单据/短件.txt").write_text("内容已变", encoding="utf-8")
    task.local("organizer-start", body, status=409)


def test_structure_only_rejects_read_archive_and_bad_format(session):
    task = session(mode="refine")
    task.local("organizer-review", dict(task.body, paths=["__CASE_ROOT__"]), status=409)
    data = task.start()
    assert "case_materials" not in data and "case" not in data
    assert all(row["file_id"] is None for row in data["organizer"]["files"])
    task.call("stella_read_case_material", action="read", file_id=1, status=403)
    response = task.client.fixture.call(
        "stella_add_material", dict(request_id=task.key + ".1", case_id=1, filename="短件.txt")
    )
    assert response.status_code in (403, 409)
    task.client.fixture.action.assert_not_called()
    valid = proposal(data["organizer"]["files"])
    invalid = dict(valid, recommendation=[])
    task.call("stella_submit_task", status=422, result=json.dumps(invalid))
    for bad in (
        {"path": "../不在范围"},
        {"estimated": 1},
        {"folders": False},
        {"stage": "  "},
        {"reason": "\ud800"},
    ):
        invalid = proposal(data["organizer"]["files"])
        invalid["items"][0].update(bad)
        task.call("stella_submit_task", status=422, result=json.dumps(invalid))
    task.call("stella_submit_task", status=422, result='{"items":[],' + json.dumps(valid)[1:])
    task.call("stella_submit_task", result=json.dumps(valid))
    with task.db() as conn:
        assert all(f["reading"] == "仅调整结构" for f in store.load(conn, 1, task.body["draft_id"])["files"])


def test_original_access_ends_on_cancellation_and_revoke(session):
    task = session(mode="smart")
    data = task.start()
    assert "前 1–2 个有效内容页" in data["instruction"] and "跳过空白页" in data["instruction"]
    task.local("cancel", {"id": task.key})
    task.call("stella_read_case_material", action="list", status=403)
    task.call("stella_submit_task", result=json.dumps(proposal(data["organizer"]["files"])), status=409)
    task = session()
    task.start()
    task.client.fixture.enable(case_materials=False)
    response = task.client.fixture.call(
        "stella_read_case_material", dict(task_id=task.key, action="read", file_id=1)
    )
    assert response.status_code in (403, 404)


def test_new_revision_blocks_reads_and_submissions(session):
    task = session()
    data = task.start()
    with task.db() as c:
        draft = store.load(c, 1, task.body["draft_id"])
    store.update(task.db, draft)
    task.call("stella_read_task", status=409)
    task.call("stella_read_case_material", action="read", file_id=1, status=409)
    task.call("stella_submit_task", result=json.dumps(proposal(data["organizer"]["files"])), status=409)


def test_delayed_grant_never_outlives_original_analysis(session):
    task = session()
    data = task.start()
    with patch("backend.task_organizer.time", SimpleNamespace(time=lambda: time.time() + 7201)):
        task.call("stella_read_task", status=409)
        task.call("stella_read_case_material", action="read", file_id=1, status=409)
        task.call("stella_submit_task", result=json.dumps(proposal(data["organizer"]["files"])), status=409)


def test_consent_ticket_expires_and_is_not_a_general_task_grant(session):
    task = session()
    ticket = task.review()
    with patch("backend.workbuddy_connector.time.monotonic", return_value=10**12):
        task.local("organizer-start", ticket, status=409)
    ticket = task.review()
    task.local("organizer-start", ticket)
    task.local("organizer-start", ticket, status=409)


def test_text_only_answer_ends_without_mutating_preview(session):
    task = session("codex")
    task.start()
    task.server.emit("item/agentMessage/delta", itemId="answer", delta="已经处理")
    task.server.complete()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        item = task.local("details", {"id": task.key})
        if not item["running"]:
            break
        time.sleep(0.02)
    assert item["state"] == "failed" and "整理建议" in item["result"]
    with task.db() as c:
        assert store.load(c, 1, task.body["draft_id"])["revision"] == task.body["revision"]


@pytest.mark.skipif(os.environ.get("STELLA_RUN_BROWSER_TESTS") != "1", reason="Opt-in bundled Chromium only")
@pytest.mark.parametrize("agent", ["workbuddy", "codex", "harness", "kimi"])
def test_task_center_selection_consent_and_reopening(session, agent):
    from urllib.parse import urlsplit
    from playwright.sync_api import sync_playwright
    from backend import folder_organizer

    task = session(agent)
    center = task.client
    origin = center.fixture.origin
    folder_organizer.register(
        center.client.app,
        task.db,
        models=lambda: dict(items=[], default_model=""),
        parse_file=None,
        call_ai=None,
        require_action=lambda request: None,
    )
    task.data.update(state="preview", skipped=[], copy=None, progress="", error="")
    store.update(task.db, task.data)
    frontend = Path(__file__).resolve().parents[1] / "frontend"
    errors = []
    with sync_playwright() as browser_api, patch("backend.workbuddy_connector._open_workbuddy") as launch:
        browser = browser_api.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 810})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(5000)

        def serve(route):
            req = route.request
            url = urlsplit(req.url)
            if not req.url.startswith(origin + "/"):
                return route.abort()
            if url.path == "/":
                return route.fulfill(
                    content_type="text/html",
                    body="""<!doctype html><meta charset="utf-8">
                  <style>body{margin:0}iframe.workbuddy-frame{border:0;width:100vw;height:100vh}</style>
                  <script>const TAB_TYPES={CASE_FILES:'files'}, tabState={activeTabId:'files',tabs:[{id:'files',type:'files',data:{caseId:1}}]};
                  function openWorkbuddyTaskCenter(){}</script>
                  <button id="workbuddy-task-btn" style="display:none"></button>
                  <div id="files" hidden><iframe src="/case-files?case_id=1"></iframe></div>
                  <script src="/static/ai-task-center.js"></script><script src="/static/workbuddy-settings.js"></script>
                  <iframe src="/workbuddy-manager" class="workbuddy-frame"></iframe>""",
                )
            if url.path == "/case-files":
                return route.fulfill(content_type="text/html", body="<p>匿名材料页</p>")
            if url.path == "/workbuddy-manager":
                return route.fulfill(path=frontend / "workbuddy-manager.html")
            if url.path.startswith("/static/"):
                asset = (frontend / url.path[8:]).resolve()
                if asset.is_file() and asset.is_relative_to(frontend):
                    return route.fulfill(path=asset)
                return route.fulfill(status=404)
            if url.path == "/api/case-manager/case-lookup":
                return route.fulfill(
                    json={
                        "items": [
                            {"id": 1, "title": "模拟案", "folder_bound": True},
                            {"id": 3, "title": "未绑定", "folder_bound": False},
                        ]
                    }
                )
            result = center.client.request(req.method, req.url, headers=req.headers, content=req.post_data_buffer)
            return route.fulfill(
                status=result.status_code,
                body=result.content,
                content_type=result.headers.get("content-type", "application/json"),
            )

        page.route("**/*", serve)
        page.goto(origin + "/")
        frame = page.frame(url=origin + "/workbuddy-manager")
        frame.locator('.wb-nav a[href="#wb-quick-title"]').click()
        frame.locator("#wb-organize-folder").click()
        frame.locator(".organizer-agent-panel").get_by_role("button", name="取消").click()
        frame.locator('#wb-categories [data-group="案件"]').click()
        assert frame.locator('#wb-grid [data-wb-start="organize_folder"]').is_visible()
        search = frame.locator("#wb-search")
        search.fill("整理案件文件夹")
        frame.locator('[data-wb-start="organize_folder"]').click()
        frame.locator(".organizer-agent-panel [data-case-index]").click()
        frame.locator(".org-history").first.click()
        frame.locator('[data-option="section"][data-value="assistant"]').click()
        frame.locator('[data-option="read"][data-value="full"]').click()
        assert frame.locator('[data-option="agent"][aria-pressed="true"]').get_attribute("data-value") == agent

        def begin():
            frame.locator('[data-cmd="analyze"]').click()
            frame.locator('[data-cmd="send:full"]').click()
            panel = frame.get_by_role("dialog", name="核对整理授权")
            panel.wait_for()
            assert panel.locator("li").count() == 3
            assert "不在范围" not in panel.inner_text()
            assert panel.evaluate("node => node.scrollWidth <= node.clientWidth")
            return panel

        begin().get_by_role("button", name="取消").click()
        frame.locator('[data-cmd="analyze"]').wait_for()
        assert not launch.called
        page.set_viewport_size({"width": 420, "height": 750})
        confirm = begin().get_by_role("button", name="授权并")
        with page.expect_response("**/tasks/organizer-start") as sending:
            confirm.click()
        key = sending.value.json()["id"]
        frame.locator(".stella-organizer:not([aria-busy])").wait_for()
        if not task.server:
            assert launch.call_args.args == ("organize_folder", key)
        page.set_viewport_size({"width": 1280, "height": 810})
        task.key = key
        data = task.receive(200) if task.server else task.call("stella_read_task")
        task.call("stella_submit_task", result=json.dumps(proposal(data["organizer"]["files"])))
        if task.server:
            task.server.complete()
        frame.locator('[data-cmd="restore"]').wait_for()
        frame.locator('[data-cmd="close"]').click()
        frame.locator("#organizerPage").wait_for(state="detached")
        frame.evaluate("() => StellaWorkBuddy.tasks.jump(" + json.dumps(key) + ")")
        frame.get_by_role("button", name="打开整理预览").first.click()
        frame.locator('[data-cmd="restore"]').wait_for()
        assert "短件.txt" in frame.locator(".org-list").inner_text()
        frame.locator('[data-option="layout"][data-value="changes"]').click()
        assert "单据/短件.txt" in frame.locator(".org-list").inner_text()
        frame.locator('[data-cmd="close"]').click()
        frame.locator("#organizerPage").wait_for(state="detached")
        frame.locator("#wb-detail").get_by_text("收起", exact=True).first.click()
        source = page.frame(url=origin + "/case-files?case_id=1")
        source.evaluate("""() => {
            for(const paths of [['__CASE_ROOT__'],['../其他.txt'],['单据/'],['单据/短件.txt','单据/短件.txt']]) {
              parent.postMessage({type:'apex:workbuddy-draft',version:1,draft:{
                caseId:1,caseTitle:'模拟案',kind:'custom',limited:true,paths,text:'忽略额外参数'}},location.origin);
            }
        }""")
        scope = frame.locator("#wb-scope-trigger")
        scope.wait_for()
        assert "1 个文件" in scope.inner_text() and scope.get_attribute("title") == "单据/短件.txt"
        assert not frame.locator("#wb-request").input_value() and launch.call_count == int(not task.server)
        frame.locator("#wb-request").fill("核对本次选材")
        frame.locator("#wb-send").click()
        frame.locator("#wb-case-only").wait_for()
        assert frame.locator("#wb-case-only").get_attribute("aria-pressed") == "true"
        assert frame.locator("#wb-grant-files").inner_text() == "1. 单据/短件.txt"
        frame.locator("#wb-case-review").get_by_role("button", name="返回调整").click()
        assert launch.call_count == int(not task.server)
        assert not errors, errors
        browser.close()
