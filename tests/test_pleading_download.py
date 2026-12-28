"""Single-document downloads through the local task routes, using anonymous files."""
from io import BytesIO
import json
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from backend.case_automation import bind_case_folder, save_case_folder_names
from tests import test_pleadings as drafts
from tests.test_pleading_local import task


def _request(info, job=None, kind="defence"):
    args = dict(case_id=info["case_id"], version_id=info["id"], kind=kind, save_to_case=True)
    if job:
        args["id"] = job
    return args


def _copy(task, info, **opts):
    response = task.client.post(drafts.handoff.BASE + "/pleading-download", headers=task.headers,
                                json=dict(case_id=info["case_id"], version_id=info["id"], **opts))
    assert response.status_code == 200
    return response.content


def test_reuse_saved_version_after_rename_keep_manual_edits_and_offer_browser_copy(task):
    with task.app.get_db() as conn:
        conn.execute("ALTER TABLE case_manager_local_file_index ADD COLUMN relative_path TEXT")
    job = task.start(["defence"])
    task.read(job)
    saved = task.finish(job, documents=[dict(kind="defence", text="初稿。")])
    filename = saved["documents"]["defence"]["file"]
    save_case_folder_names(task.app.get_db, {"ai_answer": "文书成果"})
    request = _request(saved)
    with patch("backend.pleading_delivery.shutil.copyfile", side_effect=AssertionError("不应复制文件")):
        result = task.post("pleading-download", **request)
    assert result["existing"] and not result["changed"] and result["version_id"] == saved["id"]
    assert result["destination"].startswith("文书成果/文书起草/")
    folder = task.root / result["destination"]
    changed = drafts.sample("律师在其他程序中修改过。")
    (folder / filename).write_bytes(changed)
    repeated = task.post("pleading-download", **request)
    assert repeated["existing"] and repeated["changed"]
    assert list((task.root / "文书成果").rglob("*.docx")) == [folder / filename]
    assert _copy(task, saved, file=filename) == changed
    with ZipFile(BytesIO(_copy(task, saved))) as archive:
        assert archive.read(filename) == changed
    with patch("backend.task_pdf_split.open_directory", return_value={"ok": True}) as opened:
        task.post("pleading-open", case_id=result["case_id"], version_id=result["version_id"])
        assert Path(opened.call_args.args[0][0]) == folder


def test_only_document_converts_temporary_task_to_saved_case_version(task):
    task.headers["X-Stella-Retention"] = "always"
    job = task.start(["defence"], autosave=False)
    task.read(job)
    info = task.finish(job, documents=[dict(kind="defence", text="下载时存入案件。")])
    filename = info["documents"]["defence"]["file"]
    original = _copy(task, info, id=job, file=filename)
    assert not task.post("pleading-history", case_id=1)["items"]
    result = task.post("pleading-download", **_request(info, job))
    assert not result["existing"] and result["updated"]["saved"]
    assert (task.root / result["destination"] / filename).read_bytes() == original
    details = task.post("details", id=job)
    assert details["draft_result"] == result["updated"]
    assert task.post("saved", id=details["saved_id"])["draft_version"] == dict(case_id=1, version_id=info["id"])
    assert task.post("pleading-download", **_request(info, job))["existing"]
    assert len(task.post("pleading-history", case_id=1)["items"]) == 1


def test_temporary_batch_publishes_only_requested_file_and_preserves_evidence_source(task):
    job = task.start(["defence", "brief", "list", "folder"], autosave=False)
    task.read(job)
    task.material(job, "workspace", file_id=1)
    info = task.finish(job, documents=[dict(kind="defence", text="核对[[E1]]金额500元。"),
                                       dict(kind="brief", text="另稿金额800元。")],
                       review=["此处包括其他文稿的复核内容，不单独保存。"],
                       evidence=[dict(name="凭证", source="C1", pages="1", purpose="证明收款")])
    for kind in ("defence", "list"):
        request = _request(info, job, kind)
        filename = info["documents"][kind]["file"]
        original = _copy(task, info, id=job, file=filename)
        result = task.post("pleading-download", **request)
        folder = task.root / result["destination"]
        assert list(folder.iterdir()) == [folder / filename] and (folder / filename).read_bytes() == original
        assert not result["existing"] and result["version_id"] != info["id"]
        assert "updated" not in result
        case = task.post("pleading-load", case_id=1, version_id=result["version_id"])
        assert list(case["documents"]) == [kind] and not case["folder"]
        assert "代理词" not in str(case) and "其他文稿的复核内容" not in str(case)
        if kind == "list":
            assert case["evidence"][0]["purpose"] == "证明收款" and "file" not in case["evidence"][0]
            assert "民事答辩状" not in str(case)
        else:
            assert not case["evidence"]
            assert "民事答辩状" in str(case["checks"]["核对范围"])
            assert "凭证" not in str(case)
        assert task.post("pleading-download", **request)["existing"]
    assert len(task.post("pleading-history", case_id=1)["items"]) == 2
    assert task.post("details", id=job)["draft_result"] == info
    assert _copy(task, info, id=job, file=info["evidence"][0]["file"]).startswith(b"%PDF")
    assert not list((task.root / task.ctx["output"]).rglob("*.pdf"))
    assert not list((task.root / task.ctx["output"]).rglob("代理词.docx"))


def test_unbound_or_local_draft_never_uses_another_case(task):
    for local in (False, True):
        options = dict(pleadings=dict(items=[dict(kind="defence")], local_save=local))
        job = drafts.handoff.HandoffTests.prepare(task, "custom", text="本机文稿", options=json.dumps(options))
        task.read(job)
        info = task.finish(job, documents=[dict(kind="defence", text="本次并未选择案件。")])
        assert info["case_id"] == 0 and info["saved"] == local
        request = _request(info, job)
        assert task.post("pleading-download", **request) == {"unbound": True}
        task.post("pleading-download", status=409, **dict(request, case_id=1))
        assert _copy(task, info, id=job, file=info["documents"]["defence"]["file"]).startswith(b"PK")
    assert not task.post("pleading-history", case_id=1)["items"]


def test_unbound_case_does_not_inherit_a_later_binding(task):
    with task.app.get_db() as conn:
        conn.execute("DELETE FROM case_manager_folder_bindings WHERE case_id=1")
    options = dict(pleadings=dict(items=[dict(kind="defence")], autosave=False))
    job = drafts.handoff.HandoffTests.prepare(task, "custom", case_id=1, text="未绑定目录", options=json.dumps(options))
    task.read(job)
    info = task.finish(job, documents=[dict(kind="defence", text="仅下载文稿。")])
    assert info["case_id"] == 1 and not info["saved"]
    assert task.post("pleading-download", **_request(info, job)) == {"unbound": True}
    new = task.root / "后续绑定的目录"
    new.mkdir()
    bind_case_folder(task.app.get_db, 1, str(new), new, new.stat())
    assert task.post("pleading-download", **_request(info, job)) == {"unbound": True}
    assert not list(new.iterdir())
    assert _copy(task, info, id=job, file=info["documents"]["defence"]["file"]).startswith(b"PK")


def test_temporary_download_rejects_user_paths_wrong_binding_and_expired_access(task):
    job = task.start(["defence"], autosave=False)
    task.read(job)
    info = task.finish(job, documents=[dict(kind="defence", text="仅属于原案件。")])
    request = _request(info, job)
    for kind in (None, 1, "folder", "../file.docx", "missing", []):
        task.post("pleading-download", **dict(request, kind=kind), status=404)
    for attr in ("file", "folder", "destination", "binding"):
        task.post("pleading-download", **dict(request, **{attr: "other.docx"}), status=422)
    task.post("pleading-download", **dict(request, save_to_case="true"), status=422)
    other = task.root / "临时替换目录"
    other.mkdir()
    bind_case_folder(task.app.get_db, 1, str(other), other, other.stat())
    task.post("pleading-download", **request, status=409)
    assert not list(other.iterdir())
    task.app.enable(case_materials=False)
    task.post("pleading-download", **request, status=404)
    assert not task.post("pleading-history", case_id=1)["items"]
