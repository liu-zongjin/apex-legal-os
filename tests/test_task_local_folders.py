"""Disposable project trees for the shared task material reader."""
from dataclasses import asdict, replace
from pathlib import Path
import sqlite3
import subprocess
from threading import Lock
import time

import pytest
from fastapi import HTTPException

from backend import (codex_modes, pleading_delivery, pleading_tasks, task_case_output, task_case_scope,
                     task_local_folders as local, workbuddy_recovery)
from backend.case_automation import get_case_folder_names
from backend.workbuddy_quick import CENTER_TASKS, SHORTCUTS
from backend.workbuddy_tasks import Tasks, WRITES


def project(root, text):
    root.mkdir(parents=True)
    (root / "合同.txt").write_text(text, encoding="utf-8")
    return root


def parse(path, ocr):
    assert not ocr
    return {"content": path.read_text(encoding="utf-8")}


def test_picker_and_large_inventory(tmp_path, monkeypatch):
    root = tmp_path / "材料"
    root.mkdir()
    output = root / "办案成果"
    output.mkdir()
    for i in range(1010):
        (output / f"{i:04}.txt").write_text(f"原件 {i}", encoding="utf-8")
    for name in (".隐藏.txt", "~$起草.docx", "未知.exe"):
        (root / name).touch()
    response = subprocess.CompletedProcess([], 128, "", "-128")
    monkeypatch.setattr(local.platform_files, "run", lambda *args, **kwargs: response)
    assert local.choose() is None
    response = subprocess.CompletedProcess([], 0, str(root) + "\n", "")
    chosen = local.choose()
    assert len(chosen.entries) == 1010 and chosen.unsupported == 1
    assert chosen.entries[1].relative == "办案成果/0000.txt"
    scope = local.combine(None, [chosen, local.scan(project(tmp_path / "补充", "附加材料"))])
    first = scope.listing()
    assert first["total"] == 1011 and first["next_offset"] == 80
    second = first["folders"][1]
    assert second == dict(name="补充", count=1, offset=1010)
    assert scope.listing(second["offset"])["items"][0]["filename"] == "补充/合同.txt"
    last = task_case_scope.document(scope, dict(file_id=1010), None, parse)
    assert last["filename"] == "材料/办案成果/1009.txt" and last["text"] == "原件 1009"
    assert str(tmp_path) not in repr(first)


def test_batch_search_reuses_native_pages_inside_one_scope_only(tmp_path, monkeypatch):
    import fitz
    root = project(tmp_path / "选定", "参见 XYZ.12，尾款期限另议。" * 1200)
    with fitz.open() as pdf:
        for i in range(47):
            page = pdf.new_page()
            if i != 3:
                page.insert_text((60, 60), "XYZ.12 XYZ.12 xyzA12 Payment")
        pdf.save(root / "01.pdf")
    (tmp_path / "范围外.txt").write_text("Payment")
    scope = local.scan(root)
    snapshot = asdict(scope)
    decoded = []
    extract = task_case_scope._text

    def count(path, pdf, page, parser):
        decoded.append((path.name, page))
        return extract(path, pdf, page, parser)

    monkeypatch.setattr(task_case_scope, "_text", count)
    words = ["xyz.12", "payment", "尾款", "期限"]
    cursor, hits, gaps = {}, [], []
    while cursor is not None:
        result = task_case_scope.access(scope, dict(action="search", queries=words, **cursor), None, parse)
        assert len(result["matches"]) + len(result["gaps"]) <= 80
        assert "另议" not in str(result) and "xyzA12" not in str(result) and str(root) not in str(result)
        cursor = result["next"]
        hits.extend(result["matches"])
        gaps.extend(result["gaps"])
    assert gaps == [dict(file_id=1, page=4, reason="无原生文字")]
    assert [(hit["page"], hit["query"]) for hit in hits if hit["file_id"] == 1] == [
        (page, term) for page in range(1, 48) if page != 4 for term in words[:2]]
    assert [(hit["query"], hit["match_offset"]) for hit in hits if hit["file_id"] == 2] == [
        ("xyz.12", 3), ("尾款", 10), ("期限", 12)]
    assert len(decoded) == 48 and asdict(scope) == snapshot
    # Repeating a search or following a hit to the original must not copy or decode it again.
    with monkeypatch.context() as check:
        check.setattr(task_case_scope, "_copy", lambda *args: pytest.fail("duplicated material copy"))
        old = task_case_scope.access(scope, dict(action="search", query="尾款"), None, parse)
        assert old["matches"] == [dict(file_id=2, page=1, match_offset=10, offset=0)]
        row = task_case_scope.access(scope, dict(action="read", file_id=2), None, parse)
        tail = task_case_scope.access(scope, dict(action="read", **row["next"]), None, parse)
        assert row["text"] + tail["text"] == (root / "合同.txt").read_text(encoding="utf-8")
        line = task_case_scope.access(scope, dict(action="read", file_id=1, page=47), None, parse)
        assert "Payment" in line["text"] and line["page_count"] == 47 and line["next"] is None
    assert len(decoded) == 48
    fresh = local.scan(root)
    task_case_scope.access(fresh, dict(action="read", file_id=2), None, parse)
    assert len(decoded) == 49
    (root / "合同.txt").write_text("改写后的材料", encoding="utf-8")
    for params in (dict(action="search", queries=["尾款"]), dict(action="read", file_id=2)):
        with pytest.raises(HTTPException) as exc:
            task_case_scope.access(scope, params, None, parse)
        assert exc.value.status_code == 409


def test_repeated_forward_search_preserves_cached_tail_across_cursors(tmp_path, monkeypatch):
    import fitz
    monkeypatch.setattr(task_case_scope._TextCache, "MAX_PAGES", 80)
    with fitz.open() as pdf:
        for _ in range(85):
            pdf.new_page().insert_text((60, 60), "Signed")
        pdf.save(tmp_path / "example.pdf")
    scope = local.scan(tmp_path)
    decoded = []
    extract = task_case_scope._text

    def count(path, pdf, page, parser):
        decoded.append(page)
        return extract(path, pdf, page, parser)

    monkeypatch.setattr(task_case_scope, "_text", count)
    for expected in (85, 5):
        decoded.clear()
        cursor, hits = {}, []
        while cursor is not None:
            result = task_case_scope.access(scope, dict(action="search", query="Signed", **cursor), None, parse)
            hits.extend(hit["page"] for hit in result["matches"])
            cursor = result["next"]
        assert hits == list(range(1, 86))
        assert decoded == list(range(1, expected + 1))
        assert len(scope._cache.pages) == 80
        with monkeypatch.context() as check:
            check.setattr(task_case_scope, "_copy", lambda *args: pytest.fail("recopied cached last page"))
            last = task_case_scope.access(scope, dict(action="read", file_id=1, page=85), None, parse)
            assert "Signed" in last["text"]
    # Jumping back interactively can still displace a cached page.
    decoded.clear()
    for _ in range(2):
        task_case_scope.access(scope, dict(action="read", file_id=1, page=1), None, parse)
    assert decoded == [1]


def test_batch_search_rechecks_early_cached_hits_before_returning(tmp_path):
    root = project(tmp_path / "材料", "另见附件")
    source = root / "01.txt"
    source.write_text("签收", encoding="utf-8")
    scope = local.scan(root)
    task_case_scope.access(scope, dict(action="read", file_id=1), None, parse)

    def change_first(path, ocr):
        source.write_text("未签收", encoding="utf-8")
        return parse(path, ocr)

    with pytest.raises(HTTPException) as exc:
        task_case_scope.access(scope, dict(action="search", queries=["签收", "附件"]), None, change_first)
    assert exc.value.status_code == 409


def test_scope_cache_evicts_pages_and_skips_oversize_text(tmp_path, monkeypatch):
    root = project(tmp_path / "材料", "甲" * 5000)
    for i in range(3):
        (root / f"{i}.txt").write_text(str(i), encoding="utf-8")
    scope = local.scan(root)
    monkeypatch.setattr(task_case_scope._TextCache, "MAX_PAGES", 2)
    monkeypatch.setattr(task_case_scope._TextCache, "MAX_BYTES", 1024)
    parsed = []

    def record(path, ocr):
        parsed.append(path.name)
        return parse(path, ocr)

    for index in (1, 2, 1, 3, 4, 4, 1, 2):
        task_case_scope.access(scope, dict(action="read", file_id=index), None, record)
    assert parsed == ["0.txt", "1.txt", "2.txt", "合同.txt", "合同.txt", "1.txt"]


@pytest.mark.parametrize("fields", [
    {}, dict(query="签收", queries=["尾款"]), dict(queries=[]), dict(queries="尾款"),
    dict(queries=[" "]), dict(queries=["词" * 161]), dict(queries=[True]),
    dict(queries=["尾款", "尾款"]), dict(queries=list("一二三四五六七八九")),
    dict(queries=["签收"], path="范围外.txt"),
])
def test_batch_search_validates_literal_terms(tmp_path, fields):
    scope = local.scan(project(tmp_path / "案件", "正文"))
    with pytest.raises(HTTPException) as exc:
        task_case_scope.access(scope, dict(action="search", **fields), None, parse)
    assert exc.value.status_code == 422


def test_same_names_case_and_local_keep_separate_paths(tmp_path):
    case = tmp_path / "案件"
    project(case / "材料", "案件正文")
    (case / "独有.txt").touch()
    a = project(tmp_path / "甲" / "材料", "甲正文")
    b = project(tmp_path / "乙" / "材料", "乙正文")
    (b / "其他.txt").touch()
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript("""
            CREATE TABLE case_manager_cases(id,source_status);
            INSERT INTO case_manager_cases VALUES(1,'active');
            CREATE TABLE case_manager_folder_bindings(case_id,real_path,subdirs_json);
        """)
        conn.execute("INSERT INTO case_manager_folder_bindings VALUES(1,?,'{}')", (str(case.resolve()),))
        def db():
            return conn
        bound = replace(local.scan(case), case_id=1, output=get_case_folder_names(db, case)["ai_answer"])
        scope = local.combine(bound, [local.scan(a), local.scan(b)])
        assert scope.entries[1] == bound.entries[1] and scope.binding_id == bound.binding_id
        index = {item.relative: i for i, item in scope.entries.items()}
        for name, expected in (("材料", "案件正文"), ("材料 (2)", "甲正文"), ("材料 (3)", "乙正文")):
            result = task_case_scope.access(scope, dict(action="read", file_id=index[name+"/合同.txt"]), db, parse)
            assert result["text"] == expected
        search = task_case_scope.access(scope, dict(action="search", query="乙正文"), db, parse)
        assert [m["file_id"] for m in search["matches"]] == [index["材料 (3)/合同.txt"]]
        task = dict(materials=scope, case_output=dict(sources=[dict(path=n) for n in ("合同.txt","其他.txt","独有.txt")]))
        task_case_output.source_bindings(task)
        assert list(task["case_links"]) == ["独有.txt"]
        # Only actual case paths can collide with a renamed output folder.
        conn.execute("""UPDATE case_manager_folder_bindings SET subdirs_json='{"ai_answer":"材料 (2)"}'""")
        scope.verify(db)
        conn.execute("""UPDATE case_manager_folder_bindings SET subdirs_json='{"ai_answer":"材料"}'""")
        with pytest.raises(HTTPException) as exc:
            task_case_scope.access(scope, dict(action="list"), db, parse)
        assert exc.value.status_code == 409 and "重名" in exc.value.detail
        conn.execute("DELETE FROM case_manager_folder_bindings")
        with pytest.raises(HTTPException) as exc:
            scope.verify(db)
        assert exc.value.status_code == 409
    finally:
        conn.close()


def test_pleading_local_evidence_and_internal_folder(tmp_path):
    first = project(tmp_path / "甲", "仅内部分析")
    second = project(tmp_path / "乙", "证据原文")
    scope = local.combine(None, [local.scan(first), local.scan(second)])
    options = dict(items=[dict(kind="list")], internal_folders=[1], priority=["乙/合同.txt"])
    draft = pleading_tasks.prepare(tmp_path, None, "Codex", {}, None, scope, options, [], [], True)
    assert draft["internal"] == ["C1"] and draft["priority"] == ["C2"]
    task = dict(materials=scope, pleading=draft, opened={i:e.relative for i,e in scope.entries.items()})
    bundle = dict(folder=True, evidence=[], review=[])
    response = dict(evidence=[dict(source=ref, name=ref, purpose="签约") for ref in ("C1", "C2")])
    pleading_delivery._evidence(task, response, tmp_path, bundle, None)
    assert "仅供内部分析" in bundle["review"][0]
    row, = bundle["evidence"]
    assert row["source"] == "乙/合同.txt"
    assert (tmp_path / row["file"]).read_text(encoding="utf-8") == "证据原文"
    assert pleading_delivery.SourceReview(task, None)._read("C2", {}) == ("证据原文", set())
    work = codex_modes.workspace()
    with work as directory:
        copied = codex_modes.copy_original(scope, dict(action="workspace", task_id="fixture", file_id=2), None, work)
        assert (Path(directory) / copied["workspace_file"]).read_text(encoding="utf-8") == "证据原文"
    (second / "合同.txt").write_text("已替换的文件", encoding="utf-8")
    with pytest.raises(HTTPException) as exc:
        task_case_scope.access(scope, dict(action="read", file_id=2), None, parse)
    assert exc.value.status_code == 409


def test_links_and_directory_replacement(tmp_path):
    root = project(tmp_path / "项目", "选定")
    outside = project(tmp_path / "外部", "未授权")
    try:
        (root / "链接").symlink_to(outside, target_is_directory=True)
        (root / "链接.txt").symlink_to(outside / "合同.txt")
    except OSError:
        pytest.skip("当前系统不允许创建符号链接")
    with pytest.raises(HTTPException):
        local.scan(root / "链接")
    scope = local.combine(None, [local.scan(root)])
    assert len(scope.entries) == 1
    root.rename(tmp_path / "原项目")
    outside.rename(root)
    with pytest.raises(HTTPException) as exc:
        scope.verify(None)
    assert exc.value.status_code == 409


@pytest.mark.skipif(workbuddy_recovery.PLATFORM not in ("darwin", "win32"), reason="本机加密恢复")
def test_workbuddy_recovery_keeps_local_prefix_mapping(tmp_path):
    scope = local.combine(None, [local.scan(project(tmp_path / "某项目", "正文"))])
    store = workbuddy_recovery.Recovery(tmp_path, Path.write_bytes)
    task = dict(id="WBfixture", token="fixture", state="reading", materials=scope, writing=False,
                scopes=[], deadline=time.time()+60, expires=time.monotonic()+60)
    store.save(task)
    restored = store.load(dict(token="fixture"), 1800)["WBfixture"]["materials"]
    assert restored.fingerprint() == scope.fingerprint()
    assert task_case_scope.access(restored, dict(action="read", file_id=1), None, parse)["text"] == "正文"


@pytest.fixture
def tasks():
    pool = Tasks(Lock())
    yield pool
    pool.shutdown()


@pytest.mark.parametrize("kind", ["custom", *CENTER_TASKS, *(k for k in SHORTCUTS if k != "phone")])
def test_local_references_preserve_task_permissions_and_return_target(tmp_path, tasks, kind):
    study = None
    filing = None
    if kind == "study":
        study = dict(sources=["knowledge"], scopes=["knowledge"], filters=[], format="标准版", side="", searched=set())
    if kind == "filing":
        filing = dict(type="civil", files=[dict(name="主文书.txt", visual=False)])
    task = tasks.add("token", kind, "核对", None, [{}], {}, ["主文书.txt"], study=study, filing=filing)
    original_scopes = list(task["scopes"])
    folder = local.scan(project(tmp_path / "补充", "不预读"))
    tasks.attach_materials(task, local.combine(None, [folder]), 1)
    assert task["scopes"] == original_scopes
    read = tasks.read(task, 1)
    assert read["return_via"] == WRITES.get(kind, "stella_submit_task")
    assert read["case_materials"]["items"][0]["filename"] == "补充/合同.txt"
    assert "不预读" not in str(read) and str(tmp_path) not in str(read)
    assert "stella_read_case_material" in read["rule"]
    view = tasks.view(task, True)
    assert view["case_total"] == 1 and view["case_opened"] == 0 and "本地文件夹" in view["case_scope"]
    if kind == "filing":
        assert [f["name"] for f in read["filing"]["files"]] == ["主文书.txt"]
    if kind == "archive":
        assert [f["filename"] for f in read["files"]] == ["主文书.txt"]
    if original_scopes:
        tasks.prune(dict(token="token", permissions={}))
        assert task["id"] not in tasks.items


def test_case_creation_mixed_sources_keeps_review_and_attachment_checks(tmp_path, tasks):
    folder = local.scan(project(tmp_path / "立案材料", "原告"))
    task = tasks.add("token", "create_case", "", None, [dict(file_id=1, text="其他资料")], {}, ["附件.txt"])
    tasks.attach_materials(task, local.combine(None, [folder]), 1)
    tasks.read(task, 1)
    draft = dict(title="匿名案件", parties=[dict(name="示例公司", role="原告")])
    with pytest.raises(HTTPException) as exc:
        tasks.submit(task, dict(case_draft=draft))
    assert exc.value.status_code == 409
    tasks.mark_read(task, 1, task["pages"][0])
    assert tasks.submit(task, dict(case_draft=draft))["state"] == "review"
    assert task["draft"]["parties"][0]["role"] == "原告"
    assert "materials" not in task and not task["receipts"]


@pytest.mark.parametrize("kind", [*WRITES, "create_case", "filing", "pdf_split", "custom"])
def test_codex_only_keeps_read_only_materials_for_live_followups(tmp_path, tasks, kind):
    task = tasks.add("token", kind, "核对", None, [{}], {}, [])
    folder = local.scan(project(tmp_path / "资料", "原文"))
    tasks.attach_materials(task, local.combine(None, [folder]), 0)
    task.update(codex=True, thread="thread", documents=True, running=True)
    assert "action=document" in tasks.read(task, 1)["rule"]
    tasks.finish(task, "done")
    assert ("materials" in task) == (kind == "custom")
    if kind == "custom":
        assert tasks.read(task, 1)["case_materials"]["total"] == 1
