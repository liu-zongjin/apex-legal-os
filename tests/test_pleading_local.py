"""Local drafts use only anonymous, isolated task and document fixtures."""
from base64 import b64encode
from io import BytesIO
import json
import shutil
from unittest.mock import patch

from docx import Document
from fastapi import HTTPException
import pytest

from backend import pleading_files as word, pleading_local
from backend.pleading_delivery import Delivery
from tests import test_pleadings as drafts


@pytest.fixture
def task():
    fixture = drafts.DraftTests()
    try:
        fixture.setUp()
        yield fixture
    finally:
        fixture.doCleanups()


def test_explicit_editor_save_keeps_only_one_doc_and_survives_grant_expiry(task):
    job = task.start(["defence", "list", "folder"], autosave=False, local_save=True)
    task.read(job)
    task.material(job, "workspace", file_id=1)
    info = task.finish(job, documents=[dict(kind="defence", text="详见[[E1]]。", sources=["C1 第1页"])],
                       evidence=[dict(name="收据", source="C1", pages="1", purpose="证明付款")])
    assert not info["saved"] and task.post("pleading-history", case_id=0)["items"] == []
    source = dict(case_id=1, id=job, version_id=info["id"])
    initial, digest = task.editor_copy("defence", **source)
    changed = drafts.sample("手改稿，仅供复核。")
    request = dict(source, replacement="defence", blob=b64encode(changed).decode(), editor_sha256=digest)
    task.post("pleading-revise", status=422, **request)
    task.post("pleading-revise", status=409, local=True, **dict(request, editor_sha256="0"*64))
    assert task.post("pleading-history", case_id=0)["items"] == []
    saved = task.post("pleading-revise", local=True, **request)
    assert saved["local"] and saved["saved"] and saved["case_id"] == 0 and saved["version"] == 1
    assert list(saved["documents"]) == ["defence"] and not saved["evidence"] and not saved["folder"]
    assert task.post("pleading-revise", local=True, **request)["id"] == saved["id"]
    assert task.post("pleading-history", case_id=1)["items"] == []
    assert task.editor_copy("defence", **source)[0] == initial
    assert task.editor_copy("list", **source)[0]
    stored = task.root / "data" / "pleading-versions"
    files = [path for path in stored.rglob("*") if path.is_file()]
    assert {p.name for p in files} == {"version.json", "民事答辩状.docx"}
    metadata = next(p for p in files if p.suffix == ".json").read_text(encoding="utf-8")
    assert "材料.pdf" not in metadata and "证明付款" not in metadata
    task.app.enable(case_materials=False)
    task.post("pleading-revise", status=404, local=True, **request)
    version = dict(case_id=0, version_id=saved["id"])
    assert task.editor_copy("defence", **version)[0] == changed
    task.post("pleading-editor", status=404, kind="list", **version)
    task.post("pleading-editor", status=404, kind="defence", case_id=1, version_id=saved["id"])
    entry, = task.post("pleading-history", case_id=0)["items"]
    assert entry["local"] and entry["title"] == "民事答辩状"

    # A fresh task after revocation has access only to the user's version.
    request = dict(mode="rewrite", case_id=0, base=saved["id"], kind="defence",
                   base_sha256=saved["documents"]["defence"]["sha256"], instruction="补充复核要求。")
    job = drafts.handoff.HandoffTests.prepare(task, "custom", text=request["instruction"],
                                              options=json.dumps(dict(pleadings=request)))
    data = task.read(job)
    assert "手改稿，仅供复核。" in data["pleadings"]["paragraphs"][1]["text"]
    assert "证明付款" not in json.dumps(data, ensure_ascii=False)
    revised = task.finish(job, edits=[dict(paragraph=2, old="仅供复核", new="请复核日期")])
    assert revised["version"] == 2 and revised["series"] == saved["series"] and revised["local"]
    assert task.editor_copy("defence", **version)[0] == changed
    result, _ = task.editor_copy("defence", case_id=0, version_id=revised["id"])
    assert Document(BytesIO(result)).paragraphs[1].text == "手改稿，请复核日期。"


def test_unlinked_batch_keeps_list_metadata_and_supports_later_edits(task):
    options = dict(pleadings=dict(items=[dict(kind="list"), dict(kind="defence")], local_save=True))
    job = drafts.handoff.HandoffTests.prepare(task, "custom", text="整理意见", options=json.dumps(options),
                                              files=[("收款单.txt", "仅供本次核对".encode())])
    task.read(job)
    info = task.finish(job, documents=[dict(kind="defence", text="参见[[E1]]。")],
                       evidence=[dict(name="单据", source="A1", purpose="证明履行")], review=["请核对日期。"])
    assert info["saved"] and info["local"] and info["case_id"] == 0
    assert info["evidence"] == [dict(id="E1", name="单据", purpose="证明履行")]
    assert "请核对日期。" in info["review"]
    first = dict(case_id=0, version_id=info["id"])
    source, digest = task.editor_copy("list", **first)
    other, _ = task.editor_copy("defence", **first)
    table = Document(BytesIO(source))
    table.tables[0].rows[1].cells[2].text = "已收到首期款。"
    content = BytesIO()
    table.save(content)
    request = dict(first, replacement="list", editor_sha256=digest, blob=b64encode(content.getvalue()).decode())
    saved = task.post("pleading-revise", **request)
    assert saved["version"] == 2 and saved["series"] == info["series"] and saved["local"]
    assert saved["evidence"][0]["purpose"] == "已收到首期款。"
    assert task.post("pleading-revise", **request)["id"] == saved["id"]
    assert task.post("pleading-load", latest=True, **first)["id"] == saved["id"]
    assert task.editor_copy("list", **first)[0] == source
    assert task.editor_copy("list", case_id=0, version_id=saved["id"])[0] == content.getvalue()
    assert task.editor_copy("defence", case_id=0, version_id=saved["id"])[0] == other
    assert not list((task.root / "data" / "pleading-versions").rglob("*.txt"))


def test_failed_local_save_retries_only_in_local_storage_even_with_linked_case(task):
    job = task.start(["defence"], autosave=False, local_save=True)
    task.read(job)
    with patch("backend.pleading_local.publish", side_effect=OSError("disk full")):
        failed = task.finish(job, documents=[dict(kind="defence", text="应当仅保存在本机。")])
    assert failed["save_error"] and failed["save_local"] and not failed["saved"]
    assert not task.post("pleading-history", case_id=0)["items"]
    source = dict(id=job, case_id=1, version_id=failed["id"])
    initial, _ = task.editor_copy("defence", **source)
    saved = task.post("pleading-save", **source)
    assert saved["saved"] and saved["local"] and saved["case_id"] == 0
    assert "save_error" not in saved and "save_local" not in saved
    assert task.editor_copy("defence", case_id=0, version_id=saved["id"])[0] == initial
    assert len(task.post("pleading-history", case_id=0)["items"]) == 1
    assert not task.post("pleading-history", case_id=1)["items"]
    assert not (task.root / task.ctx["output"] / "文书起草").exists()


def test_saved_history_only_links_to_explicit_local_draft(task):
    task.headers["X-Stella-Retention"] = "always"
    job = task.start(["defence"], autosave=False)
    workspace = task.read(job)["pleadings"]["output_dir"]
    body, note, text = "未存稿的正文。", "临时稿内部核对记录。", "律师手改后的正文。"
    info = task.finish(job, documents=[dict(kind="defence", text=body)], review=[note])
    key = task.post("details", id=job)["saved_id"]
    before = task.post("saved", id=key)
    assert before["draft_temporary"] and "draft_version" not in before
    source = dict(id=job, case_id=1, version_id=info["id"])
    _, digest = task.editor_copy("defence", **source)
    edited = drafts.sample(text)
    local = task.post("pleading-revise", **source, replacement="defence", editor_sha256=digest,
                      local=True, blob=b64encode(edited).decode())
    row, = task.post("history")["items"]
    assert row["id"] == key
    after = task.post("saved", id=key)
    assert after["drafting"] and after["revision"] != before["revision"]
    assert not after.get("draft_temporary") and "draft_result" not in after
    assert after["draft_version"] == {"case_id": 0, "version_id": local["id"]}
    assert task.editor_copy("defence", **after["draft_version"])[0] == edited
    database = task.app.pairing.with_name("results.sqlite3").read_bytes()
    for value in (workspace, body, note, text, b64encode(edited).decode()[:100], job, info["id"]):
        assert value not in str(after) and value.encode() not in database


def _source(tmp_path):
    delivery = Delivery(tmp_path, None, "Codex", "account")
    folder = tmp_path.resolve() / "临时稿"
    folder.mkdir()
    path = folder / "民事答辩状.docx"
    path.write_bytes(drafts.sample("未修改。"))
    row = dict(title=path.stem, file=path.name, sha=word.digest(path), refs=[], sources=[], skill="")
    info = dict(case_id=0, id="a"*32, series="20990101-12345678", date="2099-01-01", version=1,
                stage="一审", identity="匿名被告", agent="Codex", documents=dict(defence=row),
                evidence=[], saved=False, review=[], changes=[], missing=[], folder=False)
    return delivery, info, folder


def test_local_publication_requires_opt_in_and_rechecks_source_and_grant(tmp_path):
    delivery, info, source = _source(tmp_path)
    with pytest.raises(HTTPException):
        delivery.publish(info, source, lambda: None)
    assert not delivery.store.exists()

    def revoked():
        raise HTTPException(403, "授权已撤销")

    with pytest.raises(HTTPException) as exc:
        pleading_local.save_documents(delivery, info, source, revoked)
    assert exc.value.status_code == 403 and not list((delivery.store / "0").iterdir())
    saved = pleading_local.save_documents(delivery, info, source, lambda: None)
    parent, folder = delivery.load(0, saved["id"])
    path = folder / parent["documents"]["defence"]["file"]
    original = path.read_bytes()
    digest = word.digest(path)
    staged = tmp_path.resolve() / "续改"
    staged.mkdir()
    action = dict(replacement="defence", blob=drafts.sample("第二版。"), editor_sha256=digest)
    revised = delivery.revise(parent, folder, staged, action)
    checked = (saved["id"], "defence", digest)
    with pytest.raises(HTTPException) as exc:
        delivery.publish(revised, staged, lambda: path.write_bytes(drafts.sample("外部修改。")), editor_source=checked)
    assert exc.value.status_code == 409 and len(delivery.history(0)) == 1
    path.write_bytes(original)
    second = delivery.publish(revised, staged, lambda: None, editor_source=checked)
    version, folder = delivery.load(0, second["id"])
    (folder / version["documents"]["defence"]["file"]).write_bytes(drafts.sample("另有修改。"))
    with pytest.raises(HTTPException) as exc:
        delivery.publish(revised, staged, lambda: None, editor_source=checked)
    assert exc.value.status_code == 409
    branch = delivery.revise(parent, path.parent, staged, dict(action, blob=drafts.sample("另存分支。")))
    assert delivery.publish(branch, staged, lambda: None, editor_source=checked)["version"] == 3


def test_agent_account_and_path_isolation(tmp_path):
    delivery, info, source = _source(tmp_path)
    record = pleading_local.save_documents(delivery, info, source, lambda: None)
    reopened = Delivery(tmp_path, None, "Codex", "account")
    saved, folder = reopened.load(0, record["id"])
    assert saved == record
    for agent, owner in (("Codex", "other"), ("WorkBuddy", "account")):
        other = Delivery(tmp_path, None, agent, owner)
        assert not other.history(0)
        with pytest.raises(HTTPException) as exc:
            other.load(0, record["id"])
        assert exc.value.status_code == 404
        shutil.copytree(folder, other.store / "0" / folder.name)
        with pytest.raises(HTTPException) as exc:
            other.load(0, record["id"])
        assert exc.value.status_code == 409 and not other.history(0)
    for case_id, key in ((False, record["id"]), (0, "../outside"), (0, None)):
        with pytest.raises(HTTPException):
            reopened.load(case_id, key)
    path = folder / record["documents"]["defence"]["file"]
    path.rename(folder / "其他.docx")
    try:
        path.symlink_to(source / path.name)
    except OSError:
        pytest.skip("Windows 用户没有创建符号链接权限")
    with pytest.raises(HTTPException) as exc:
        reopened.load(0, record["id"])
    assert exc.value.status_code == 409 and not reopened.history(0)
