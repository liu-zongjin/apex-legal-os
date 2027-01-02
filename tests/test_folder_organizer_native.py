"""Real organizer endpoints, private temporary case, simulated vision and OCR only."""

import asyncio
import io
import json
import sqlite3
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zipfile import ZipFile

import fitz
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from PIL import Image

from backend import ai_capabilities, case_automation, folder_organizer
from backend.ocr_service import OcrSettings


def png():
    result = io.BytesIO()
    Image.new("RGB", (48, 48), "green").save(result, "PNG")
    return result.getvalue()


def mixed_pdf(path, pages=2):
    with fitz.open() as doc:
        for i in range(pages):
            page = doc.new_page(width=120, height=120)
            page.insert_image(page.rect, stream=png())
            if not i:
                page.insert_text((10, 20), "Native text", fontsize=7)
        doc.save(path)


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "虚构案卷"
    root.mkdir()

    def db():
        conn = sqlite3.connect(tmp_path / "case.db")
        conn.row_factory = sqlite3.Row
        return conn

    with db() as c:
        c.execute("CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT)")
        c.execute("INSERT INTO case_manager_cases VALUES(1,'匿名示例')")
    case_automation.ensure_case_automation_schema(db)
    case_automation.bind_case_folder(db, 1, str(root), root, root.stat())
    state = SimpleNamespace(
        root=root,
        key="simulated-key",
        revision="v1",
        actual="fixture",
        visual=AsyncMock(return_value=False),
        ocr=Mock(return_value="识读内容"),
        parser=Mock(return_value={"content": "正文"}),
        batches=[],
        prompts=[],
        respond=None,
        votes=[],
        pictures=[],
    )
    monkeypatch.setattr(ai_capabilities, "resolve_image_input", state.visual)
    cfg = OcrSettings(lambda name, default="": state.key if name == "SCNET_API_KEY" else default, None)

    async def model(selected, messages):
        assert selected == "fixture"
        content = messages[-1]["content"]
        if isinstance(content, list):
            state.pictures.append(content[0]["text"])
            if len(state.pictures) == 2:
                raise HTTPException(502, "模拟单页处理失败")
            return "识读内容", "", state.actual
        files = json.loads(content.split("\n清单：")[-1])
        state.prompts.append(content)
        state.batches.append(files)
        result = dict(
            business="court",
            recommendation="time",
            reason="首批",
            subtype="首批",
            items=[dict(id=f["id"], stage="一审", kind="证据") for f in files],
        )
        if state.votes:
            result.update(state.votes.pop(0))
        if state.respond:
            await state.respond(files, result)
        return json.dumps(result), "", state.actual

    app = FastAPI()
    folder_organizer.register(
        app,
        db,
        models=lambda: dict(items=[dict(value="fixture", label="模拟模型", revision=state.revision)]),
        parse_file=state.parser,
        call_ai=model,
        require_action=lambda request: None,
        ocr_config=cfg,
        ocr_page=state.ocr,
    )
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 1234)) as client:
        base = "/api/case-manager/cases/1/organizer/"

        def post(name, status=200, **body):
            response = client.post(base + name, json=body)
            assert response.status_code == status, response.text[:400]
            return response.json()

        def analyze(*, ocr=False, mode="full", status=200, draft=None, **options):
            d = draft or post("scan", all=True)
            state.id = d["id"]
            fields = dict(
                draft_id=d["id"],
                revision=d["revision"],
                mode=mode,
                agent="native",
                model="fixture",
                instruction="核对",
                model_revision="v1",
                approved=True,
                ocr=ocr,
                ocr_revision=cfg.revision(),
            )
            return post("analyze", status, **dict(fields, **options))

        def done():
            until = time.monotonic() + 8
            while time.monotonic() < until:
                data = client.get(base + "draft", params={"draft_id": state.id}).json()
                if not data["running"]:
                    assert data["state"] == "preview"
                    return data
                time.sleep(0.02)
            pytest.fail("未能在限制时间内生成预览")

        state.home = lambda: client.get(base + "home").json()
        state.post, state.analyze, state.done = post, analyze, done
        yield state


def test_text_only_keeps_mixed_pdf_without_ocr_and_checks_account(fixture):
    s = fixture
    mixed_pdf(s.root / "单据.pdf")
    info = s.home()["ocr"]
    assert "SCNet" in info["provider"] and info["configured"] and s.key not in str(info)
    s.key = ""
    assert not s.home()["ocr"]["configured"]
    assert "SCNet" in s.analyze(ocr=True, status=409)["detail"]
    s.key = "simulated-second"
    s.analyze(ocr=True, ocr_revision=info["revision"], status=409)
    s.analyze()
    data = s.done()
    assert not data["error"] and "部分" in data["files"][0]["reading"]
    assert "Native text" in str(s.batches) and "识读内容" not in str(s.batches)
    s.ocr.assert_not_called()


def test_full_vision_keeps_good_pages_continues_after_failure_and_skips_ocr(fixture):
    s = fixture
    mixed_pdf(s.root / "单据.pdf", 101)
    s.visual.return_value = True
    s.analyze(ocr=True)
    data = s.done()
    assert not data["error"] and "部分" in data["files"][0]["reading"]
    assert "识读内容" in str(s.batches) and "101 页" in s.pictures[-1] and len(s.pictures) == 101
    s.ocr.assert_not_called()


def test_per_page_guard_stops_after_ocr_account_change(fixture):
    s = fixture
    mixed_pdf(s.root / "单据.pdf")

    def change(image, **kwargs):
        assert image.startswith(b"\x89PNG") and kwargs == dict(api_key=s.key, filename="page.png", retry_count=1)
        s.key = "changed"
        return "不再继续"

    s.ocr.side_effect = change
    s.analyze(ocr=True)
    data = s.done()
    assert "SCNet OCR 配置已变化" in data["error"] and not s.batches
    s.ocr.assert_called_once()


def test_cancellation_prevents_the_next_ocr_upload(fixture):
    s = fixture
    mixed_pdf(s.root / "单据.pdf")
    started, release = threading.Event(), threading.Event()

    def wait(image, **kwargs):
        started.set()
        release.wait(4)
        return "单页"

    s.ocr.side_effect = wait
    run = s.analyze(ocr=True)
    try:
        assert started.wait(3)
        s.post("stop", draft_id=run["id"], revision=run["revision"])
    finally:
        release.set()
    assert "已停止" in s.done()["error"] and not s.batches
    s.ocr.assert_called_once()


def test_office_embedded_image_and_unreadable_sibling(fixture):
    s = fixture
    with ZipFile(s.root / "表单.docx", "w") as doc:
        doc.writestr("word/media/image1.png", png())
    (s.root / "损坏.xlsx").write_bytes(b"invalid")
    s.analyze(ocr=True)
    result = s.done()
    readings = {row["src"]: row["reading"] for row in result["files"]}
    assert not result["error"] and "无法" in readings["损坏.xlsx"]
    assert "识读内容" in str(s.batches) and "正文" in str(s.batches)
    assert s.parser.call_args.args[1] is False
    s.ocr.assert_called_once()


@pytest.mark.parametrize("visual", [True, False])
def test_model_change_rejected_including_vision(fixture, visual):
    s = fixture
    mixed_pdf(s.root / "单据.pdf")
    s.visual.return_value = visual
    s.actual = "unapproved"
    s.analyze()
    assert "与本次授权不一致" in s.done()["error"]
    assert not s.batches if visual else not s.pictures
    s.ocr.assert_not_called()


def test_majority_recommendation_uses_matching_reason_without_reopening_files(fixture):
    s = fixture
    for i in range(25):
        (s.root / f"{i}.txt").write_text("原文不能发送", encoding="utf-8")
    later = dict(business="nonlitigation", recommendation="kind", reason="多数意见", subtype="常年法律顾问")
    s.votes = [{}, later, later]
    s.analyze(mode="refine", ocr=True)
    data = s.done()
    assert not data["error"] and all(data[k] == v for k, v in later.items() if k != "reason")
    assert "不一致" in data["reason"] and "多数意见" in data["reason"] and "13/25" in data["reason"]
    assert "原文不能发送" not in str(s.batches)
    s.visual.assert_not_awaited()
    s.ocr.assert_not_called()
    s.parser.assert_not_called()
    s.votes = [{"business": []}]
    s.analyze(mode="refine")
    assert "业务类型" in s.done()["error"]


def revise(s, draft, **fields):
    return s.post("revise", draft_id=draft["id"], revision=draft["revision"], **fields)


def test_smart_screens_all_titles_before_opening_only_requested_files(fixture):
    s = fixture
    for folder in ("本次材料", "排除目录", "手工锁定目录"):
        (s.root / folder).mkdir()
    for i in range(25):
        (s.root / "本次材料" / f"20261230收件一审证据{i:02}.txt").write_text("样例")
    (s.root / "排除目录" / "不应发出.txt").write_text("排除")
    (s.root / "手工锁定目录" / "手工指定.txt").write_text("已锁定")
    d = s.post("scan", all=True)
    for prefix, fields in [("排除目录", {"keep": True}), ("手工锁定目录", {"stage": "二审"})]:
        key = next(f["id"] for f in d["files"] if f["src"].startswith(prefix))
        d = revise(s, d, ids=[key], fields=fields)
    s.parser.return_value = {"content": "头" * 2400 + "不应发送的尾页"}

    async def respond(files, result):
        body = "本次材料" in files[0]
        if not body:
            s.parser.assert_not_called()
        for f, row in zip(files, result["items"]):
            row.update(
                received="2026-12-30",
                reason="以正文为准" if body else "文件名有日期与证据编号",
                needs_content=not body and f["原名"].endswith("00.txt"),
                reading="伪造的阅读状态",
            )

    s.respond = respond
    s.analyze(mode="smart", draft=d)
    data = s.done()
    assert not data["error"]
    assert [len(b) for b in s.batches] == [24, 1, 1]
    assert all("本次材料" not in f for batch in s.batches[:2] for f in batch)
    assert s.batches[2][0]["本次材料"] == "头" * 2400
    for text in s.prompts:
        assert not any(
            name in text for name in ["排除目录", "不应发出", "手工锁定目录", "手工指定.txt", str(s.root)]
        )
        context = json.loads(text.split("\n清单：")[0].splitlines()[-1])
        overview = context["本次获准分析的目录概况"]
        assert overview["材料总数"] == 25 and overview["目录份数"] == {"本次材料": 25}
    s.parser.assert_called_once()
    assert s.parser.call_args.args[0].name.endswith("00.txt")
    requested = next(f for f in data["files"] if f["src"].endswith("00.txt"))
    assert requested["reading"] == "部分正文" and requested["reason"] == "以正文为准"
    assert sum(f["reading"] == "仅看名称" for f in data["files"] if f["src"].startswith("本次材料")) == 24


@pytest.mark.parametrize("strategy", ["time", "party"])
def test_smart_verifies_a_missing_stage_or_submitter_before_filing(fixture, strategy):
    s = fixture
    name = "20261230收件证据.txt" if strategy == "time" else "二审证据.txt"
    (s.root / name).write_text("二审提交人 原告")
    s.parser.return_value = {"content": "二审提交人 原告"}
    d = revise(s, s.post("scan", all=True), options={"strategy": strategy})

    async def respond(files, result):
        seen = "本次材料" in files[0]
        result["items"][0].update(
            needs_content=False, stage="二审" if seen or strategy == "party" else "一审",
            party="原告" if seen else "被告", reason="读取提交凭据" if seen else "仅按名称猜测",
        )

    s.respond = respond
    s.analyze(mode="smart", draft=d)
    result = s.done()
    assert not result["error"] and len(s.batches) == 2
    s.parser.assert_called_once()
    assert "二审提交人 原告" in s.batches[1][0]["本次材料"]
    f = result["files"][0]
    assert f["stage"] == "二审" and f["party"] == "原告"
    assert f["dst"].startswith("二审/原告/" if strategy == "party" else "二审/20261230")


def test_smart_uses_only_authorized_evidence_lists_and_does_not_read_twice(fixture):
    s = fixture
    folder = s.root / "补充证据"
    folder.mkdir()
    for name in ("4.甲乙往来通话文字稿.txt", "证据清单.txt", "另版证据清单.txt"):
        (folder / name).write_text("模拟材料")
    d = s.post("scan", all=True)
    keys = [f["id"] for f in d["files"] if "另版" not in f["src"]]
    d = revise(s, d, options={"strategy": "party"}, scope=keys)
    s.parser.side_effect = [
        {"content": "证据清单\n提交人：甲公司（原告）\n4\t甲乙往来通话文字稿\t内容"},
        {"content": "通话双方分别为甲和乙"},
    ]
    s.analyze(mode="smart", draft=d)
    out = s.done()
    assert not out["error"]
    assert [c.args[0].name for c in s.parser.call_args_list] == ["证据清单.txt", "4.甲乙往来通话文字稿.txt"]
    assert all("另版" not in x for x in s.prompts)
    assert all(f["party"] == "原告甲公司" for f in out["files"] if f["id"] in keys)


def test_smart_reads_first_two_effective_pdf_pages_not_the_back_of_the_file(fixture, monkeypatch):
    from backend import file_vision

    s = fixture
    with fitz.open() as doc:
        doc.new_page()
        doc.new_page().insert_text((80, 80), "Page 2 of 80")
        blank = io.BytesIO()
        Image.new("L", (100, 100), 255).save(blank, "PNG")
        page = doc.new_page()
        page.insert_image(page.rect, stream=blank.getvalue())
        doc.new_page().insert_textbox((10, 20, 580, 800), "Petition " * 360, fontsize=6)
        doc.new_page()
        doc.new_page().insert_text((50, 50), "Filed by claimant")
        page = doc.new_page()
        page.insert_image(page.rect, stream=png())
        doc.new_page().insert_text((50, 50), "Do not send this tail")
        doc.save(s.root / "扫描件.pdf")
    inspect = Mock(wraps=file_vision.profile_page)
    monkeypatch.setattr(file_vision, "profile_page", inspect)
    s.visual.return_value = True
    s.analyze(mode="smart", ocr=True)
    result = s.done()
    assert not result["error"]
    assert inspect.call_count == 6
    content = s.batches[1][0]["本次材料"]
    assert "Petition" in content and "Filed by claimant" in content
    assert "Page 2" not in content and "Do not send" not in content
    assert not s.pictures and result["files"][0]["reading"] == "部分正文 · 第 4、6 页"
    s.ocr.assert_not_called()


def test_smart_scans_and_native_text_share_one_two_page_budget(fixture):
    s = fixture
    with fitz.open() as doc:
        doc.new_page().insert_text((50, 50), "Hearing notice")
        for _ in range(2):
            page = doc.new_page()
            page.insert_image(page.rect, stream=png())
        doc.new_page().insert_text((50, 50), "Do not send")
        doc.save(s.root / "附件.pdf")
    s.visual.return_value = True
    s.analyze(mode="smart", ocr=True)
    data = s.done()
    assert not data["error"]
    assert len(s.pictures) == 1 and "第 2 页" in s.pictures[0]
    content = s.batches[1][0]["本次材料"]
    assert "Hearing notice" in content and "识读内容" in content and "Do not send" not in content
    assert data["files"][0]["reading"] == "部分正文 · 第 1、2 页"
    s.ocr.assert_not_called()


def test_smart_prefers_usable_native_layer_over_repeating_the_same_scan(fixture):
    s = fixture
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_image(page.rect, stream=png())
        page.insert_textbox((20, 50, 570, 750), "Native layer of the document " * 24, fontsize=9)
        doc.save(s.root / "附件.pdf")
    s.visual.return_value = True
    s.analyze(mode="smart", ocr=True)
    result = s.done()
    assert not result["error"] and not s.pictures
    assert "Native layer" in s.batches[1][0]["本次材料"]
    s.ocr.assert_not_called()


def test_smart_scan_failure_does_not_send_an_extra_page_or_fall_back_to_ocr(fixture):
    s = fixture
    mixed_pdf(s.root / "附件.pdf", 5)
    s.visual.return_value = True
    s.analyze(mode="smart", ocr=True)
    result = s.done()
    assert not result["error"]
    assert len(s.pictures) == 2
    assert result["files"][0]["reading"] == "部分正文 · 第 1 页，1 页图像未读"
    s.ocr.assert_not_called()


def test_smart_honors_explicit_text_page_breaks(fixture):
    s = fixture
    (s.root / "附件.txt").write_text("分页内容")
    s.parser.return_value = {"content": "\f- 2 -\f第一段正文\f\f第二段正文\f不应发送的尾页"}
    s.analyze(mode="smart")
    data = s.done()
    assert not data["error"]
    content = s.batches[1][0]["本次材料"]
    assert "第一段正文" in content and "第二段正文" in content and "不应发送" not in content
    assert data["files"][0]["reading"].startswith("部分正文")


def test_smart_limits_unpaginated_workbook_to_first_two_nonempty_sheets(fixture):
    s = fixture
    with ZipFile(s.root / "清单.xlsx", "w") as book:
        book.writestr("xl/media/image1.png", png())
    s.parser.return_value = {"content": "【工作表：空】\n\n【工作表：甲】\n第一项\n\n【工作表：乙】\n第二项\n\n【工作表：后续】\n第三项"}
    s.analyze(mode="smart", ocr=True)
    result = s.done()
    assert not result["error"] and result["files"][0]["reading"].startswith("部分正文")
    content = s.batches[1][0]["本次材料"]
    assert "第一项" in content and "第二项" in content and "第三项" not in content
    s.ocr.assert_not_called()


def test_smart_word_breaks_include_tables_and_only_early_embedded_images(fixture):
    from docx import Document
    from backend.file_text import read_docx

    s = fixture
    doc = Document()
    doc.add_page_break()
    doc.add_paragraph("卷首文字")
    doc.add_picture(io.BytesIO(png()))
    doc.add_page_break()
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "表格文字"
    doc.add_page_break()
    doc.add_paragraph("不应发送的尾页")
    late = io.BytesIO()
    Image.new("RGB", (64, 64), "blue").save(late, "PNG")
    doc.add_picture(late)
    doc.save(s.root / "附件.docx")
    s.parser.side_effect = lambda path, _: {"content": read_docx(path)}
    s.visual.return_value = True
    s.analyze(mode="smart", ocr=True)
    data = s.done()
    assert not data["error"]
    content = s.batches[1][0]["本次材料"]
    assert "卷首文字" in content and "表格文字" in content and "不应发送" not in content
    assert len(s.pictures) == 1 and "识读内容" in content
    assert data["files"][0]["reading"].startswith("部分正文")
    s.ocr.assert_not_called()


def test_smart_limits_blank_scan_search_and_never_reads_a_later_unrelated_page(fixture):
    s = fixture
    with fitz.open() as doc:
        for _ in range(8):
            doc.new_page()
        doc.new_page().insert_text((50, 50), "Do not send")
        doc.save(s.root / "扫描件.pdf")
    s.analyze(mode="smart")
    result = s.done()
    item = result["files"][0]
    assert not result["error"] and item["action"] == "review"
    assert "全面阅读" in item["reading"] and len(s.batches) == 1
    s.ocr.assert_not_called()


def test_smart_unavailable_and_insufficient_content_stays_for_review(fixture):
    s = fixture
    for name in ("损坏.xlsx", "不支持.xyz", "空白.txt", "仍需确认.txt"):
        (s.root / name).write_bytes(b"sample")
    d = s.post("scan", all=True)
    d = revise(s, d, scope=[f["id"] for f in d["files"]])
    s.parser.side_effect = lambda path, _: {"content": "" if path.name == "空白.txt" else "正文线索不全"}

    async def respond(files, result):
        for row in result["items"]:
            row.update(needs_content=True, received="2026-12-30")

    s.respond = respond
    s.analyze(mode="smart", draft=d)
    data = s.done()
    assert not data["error"] and [len(b) for b in s.batches] == [4, 1]
    assert s.batches[1][0]["原名"] == "仍需确认.txt"
    readings = {f["src"]: f["reading"] for f in data["files"]}
    assert "格式不支持" in readings["不支持.xyz"] and "无法" in readings["损坏.xlsx"]
    assert "未提取" in readings["空白.txt"] and "已读" in readings["仍需确认.txt"]
    assert all(f["action"] == "review" and f["dst"] == f["src"] for f in data["files"])


@pytest.mark.parametrize("locked", [False, True])
def test_smart_uses_recommended_strategy_unless_user_selected_one(fixture, locked):
    s = fixture
    (s.root / "20261230收件一审证据.txt").write_text("样例")
    d = s.post("scan", all=True)
    if locked:
        d = revise(s, d, options={"strategy": "time"})

    async def respond(files, result):
        result["recommendation"] = "party"
        result["items"][0].update(needs_content=False, reason="收件日期明确", received="2026-12-30")

    s.respond = respond
    s.analyze(mode="smart", draft=d)
    data = s.done()
    assert not data["error"]
    assert len(s.batches) == (1 if locked else 2)
    assert s.parser.call_count == (0 if locked else 1)


def test_smart_second_pass_replaces_votes_not_append(fixture):
    s = fixture
    for i in range(3):
        (s.root / f"20261230收件一审证据{i}.txt").write_text("样例")

    async def respond(files, result):
        body = "本次材料" in files[0]
        if body:
            result.update(business="arbitration", recommendation="kind", reason="正文支持仲裁")
        for f, row in zip(files, result["items"]):
            row.update(needs_content=not body and not f["原名"].endswith("2.txt"), reason="有材料线索")

    s.respond = respond
    s.analyze(mode="smart")
    data = s.done()
    assert not data["error"] and [len(b) for b in s.batches] == [3, 2]
    assert len(data["files"]) == 3 and data["business"] == "arbitration" and data["recommendation"] == "kind"
    assert "2/3" in data["reason"] and "正文支持仲裁" in data["reason"]


def test_smart_stop_after_titles_prevents_content_access(fixture):
    s = fixture
    (s.root / "待认领.txt").write_text("未调阅")
    started, release = threading.Event(), threading.Event()

    async def respond(files, result):
        result["items"][0]["needs_content"] = True
        started.set()
        await asyncio.to_thread(release.wait, 4)

    s.respond = respond
    job = s.analyze(mode="smart")
    try:
        assert started.wait(3)
        s.post("stop", draft_id=job["id"], revision=job["revision"])
    finally:
        release.set()
    assert "已停止" in s.done()["error"]
    assert len(s.batches) == 1
    s.parser.assert_not_called()


@pytest.mark.parametrize("problem", ["id", "flag", "changed"])
def test_smart_checks_scope_response_and_file_identity_before_reading(fixture, problem):
    s = fixture
    path = s.root / "原件.txt"
    path.write_text("原始内容")

    async def respond(files, result):
        row = result["items"][0]
        row["needs_content"] = True
        if problem == "id":
            row["id"] = "another-id"
        elif problem == "flag":
            row["needs_content"] = "true"
        else:
            path.write_text("标题判断完成后已被其他程序编辑")

    s.respond = respond
    s.analyze(mode="smart")
    assert s.done()["error"] and len(s.batches) == 1
    s.parser.assert_not_called()


def test_invalid_smart_strategy_retains_current_rule_and_discloses_fallback(fixture):
    s = fixture
    (s.root / "20261230收件一审证据.txt").write_text("样例")
    s.votes = [dict(recommendation="invalid")]
    s.analyze(mode="smart")
    data = s.done()
    assert not data["error"] and data["recommendation"] == "time" and "沿用当前方式" in data["reason"]
    s.parser.assert_not_called()


def test_weight_by_files_not_batches_and_choose_an_observed_pair(fixture):
    s = fixture
    for i in range(16):
        (s.root / f"{i:02}.txt").write_text("样例")
    s.parser.side_effect = lambda path, _: {"content": "案" * (6000 if int(path.stem) >= 12 else 1)}
    outlier = dict(business="arbitration", recommendation="party", reason="少数批次")
    s.votes = [{}, outlier, outlier]
    s.analyze()
    data = s.done()
    assert not data["error"] and [len(b) for b in s.batches] == [12, 2, 2]
    assert data["business"] == "court" and data["recommendation"] == "time"
    assert "首批" in data["reason"] and "12/16" in data["reason"]


def test_ties_prefer_current_business_then_current_strategy_within_it(fixture):
    s = fixture
    for i in range(48):
        (s.root / f"{i:02}.txt").write_text("样例")
    alt = dict(business="arbitration", recommendation="party")
    s.votes = [alt, alt, dict(recommendation="kind"), dict(recommendation="time", reason="匹配理由")]
    s.analyze(mode="refine")
    data = s.done()
    assert not data["error"]
    assert data["business"] == "court" and data["recommendation"] == "time"
    assert "匹配理由" in data["reason"] and "不一致" in data["reason"]
    s.parser.assert_not_called()


def test_title_based_guess_of_an_unseen_date_triggers_a_targeted_read(fixture):
    s = fixture
    (s.root / "鉴定申请.txt").write_text("收件日 2026-12-31")
    s.parser.return_value = {"content": "收件日 2026-12-31"}

    async def respond(files, result):
        body = "本次材料" in files[0]
        result["items"][0].update(
            needs_content=False,
            special="鉴定程序",
            kind="鉴定材料",
            received="2026-12-31" if body else "2026-12-30",
            reason="收件记录" if body else "仅依据名称",
        )

    s.respond = respond
    s.analyze(mode="smart")
    data = s.done()
    assert not data["error"]
    assert len(s.batches) == 2 and s.parser.call_count == 1
    assert data["files"][0]["dst"].startswith("鉴定程序/20261231/")


@pytest.mark.parametrize("strategy", ["party", "time"])
def test_smart_uses_main_rule_when_special_folders_disabled(fixture, strategy):
    s = fixture
    (s.root / "鉴定申请.txt").write_text("原告提交，收件日 2026-12-31")
    s.parser.return_value = {"content": "原告提交，收件日 2026-12-31"}
    draft = revise(s, s.post("scan", all=True), options={"strategy": strategy, "special": False})

    async def respond(files, result):
        body = "本次材料" in files[0]
        result["items"][0].update(
            needs_content=False,
            special="鉴定程序",
            kind="鉴定材料",
            party="原告" if body else "",
            received="2026-12-31" if body else "",
            reason="收件记录" if body else "仅依据名称",
        )

    s.respond = respond
    s.analyze(mode="smart", draft=draft)
    data = s.done()
    assert not data["error"]
    assert len(s.batches) == 2 and s.parser.call_count == 1
    assert data["files"][0]["dst"].startswith("一审/" + ("原告/" if strategy == "party" else "20261231/"))
