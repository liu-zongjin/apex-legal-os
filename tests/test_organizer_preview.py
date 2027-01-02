"""Read-only previews must stay in the exact scanned case, file and revision."""

from io import BytesIO

import fitz
import pytest
from docx import Document
from PIL import Image

from backend import attachment_preview
from tests import test_folder_organizer as workflow


@pytest.fixture
def case():
    fixture = workflow.FolderOrganizer()
    fixture.setUp()
    try:
        yield fixture
    finally:
        fixture.doCleanups()


def request(case, draft, name, *, base=workflow.BASE, headers=None, **kwargs):
    file_id = next(f["id"] for f in draft["files"] if f["src"] == name)
    body = dict(draft_id=draft["id"], revision=draft["revision"], file_id=file_id)
    return case.client.post(base + "preview", json={**body, **kwargs}, headers=headers)


def test_original_content_is_inert_and_no_read_is_sent_to_ai(case):
    path = case.add("证据/聊天记录.png")
    Image.new("RGB", (20, 40), "green").save(path)
    case.add("内容.txt", "<script>例子</script>")
    document = Document()
    document.add_paragraph("文书正文")
    document.add_table(rows=1, cols=1).cell(0, 0).text = "表格正文"
    document.save(case.root / "文书.docx")
    case.add("伪装.pdf", "<script>test()</script>")
    draft = case.post("scan", all=True)
    item = next(f for f in draft["files"] if f["src"] == "内容.txt")
    draft = case.post("revise", draft, ids=[item["id"]], fields={"keep": True})
    result = request(case, draft, "内容.txt")
    assert result.text == "<script>例子</script>" and result.headers["content-type"].startswith("text/plain")
    assert "no-store" in result.headers["cache-control"]
    assert result.headers["x-content-type-options"] == "nosniff"
    assert request(case, draft, "文书.docx").text == "文书正文\n\n表格正文"
    unsupported = request(case, draft, "伪装.pdf")
    assert unsupported.status_code == 415 and "打开原件" in unsupported.json()["detail"]
    png = request(case, draft, "证据/聊天记录.png")
    assert png.headers["content-type"] == "image/png" and png.content == path.read_bytes()
    after = case.client.get(workflow.BASE + "draft", params={"draft_id": draft["id"]}).json()
    assert after == draft and not case.calls and not case.reads


def test_local_preview_changes_only_the_generated_truncation_notice(case):
    original = "原文\n\n— 仅显示前 50 万字，请下载查看全文 —"
    case.add("短文.txt", original)
    case.add("长文.txt", original + "例" * 500_000)
    draft = case.post("scan", all=True)
    assert request(case, draft, "短文.txt").text == original
    result = request(case, draft, "长文.txt")
    assert result.text.startswith(original) and result.text.endswith("请打开原件查看全文 —")
    assert int(result.headers["content-length"]) == len(result.content)
    assert "no-store" in result.headers["cache-control"]


def test_pdf_page_continuation_revalidates_original_and_scope(case):
    with fitz.open() as document:
        for n in range(3):
            document.new_page(width=90 + n, height=120).insert_text((10, 25), str(n))
        path = case.root / "申请.pdf"
        document.save(path)
    case.add("相邻.txt")
    draft = case.post("scan", all=True)
    first = request(case, draft, path.name)
    assert first.headers["content-type"] == "image/png" and first.headers["X-Preview-Pages"] == "3"
    token = first.headers["X-Preview-Id"]
    with Image.open(BytesIO(first.content)) as image:
        assert image.size == tuple(int(first.headers[f"X-Preview-{key}"]) for key in ("Width", "Height"))
    try:
        third = request(case, draft, path.name, page=3, preview_id=token)
        assert third.status_code == 200 and third.content != first.content
        assert third.headers["X-Preview-Id"] == token and third.headers["X-Preview-Pages"] == "3"
        assert request(case, draft, path.name, page=4, preview_id=token).status_code == 422
        assert request(case, draft, "相邻.txt", page=2, preview_id=token).status_code == 410
        changed = case.post("revise", draft, options={"strategy": "kind"})
        assert request(case, draft, path.name, page=2, preview_id=token).status_code == 409
        assert request(case, changed, path.name, page=2, preview_id=token).status_code == 410
        new = request(case, changed, path.name, page=2)
        new_token = new.headers["X-Preview-Id"]
        try:
            path.write_text("新的文件")
            assert request(case, changed, path.name, page=3, preview_id=new_token).status_code == 409
        finally:
            attachment_preview._forget_pdf(new_token)
    finally:
        attachment_preview._forget_pdf(token)


def test_no_unlisted_path_or_other_case_is_accepted(case):
    path = case.add("样本.txt")
    case.add("未获选.txt")
    draft = case.post("scan", all=True, paths=[path.name])
    assert request(case, draft, path.name, path="未获选.txt").status_code == 400
    assert request(case, draft, path.name, file_id="未获选.txt").status_code == 404
    assert request(case, draft, path.name, base=workflow.BASE.replace("/1/", "/2/")).status_code == 404
    assert request(case, draft, path.name, headers={"x-forwarded-for": "127.0.0.1"}).status_code == 403
    assert request(case, draft, path.name, page=True).status_code == 400
    path.unlink()
    path.symlink_to(case.root / "未获选.txt")
    assert request(case, draft, path.name).status_code == 409


def test_large_book_jump_stays_within_local_cache_budget(case, monkeypatch):
    with fitz.open() as pdf:
        pdf.new_page()
        pdf.new_page().insert_text((24, 80), "Exhibit B")
        content = pdf.tobytes()
    monkeypatch.setattr(attachment_preview, "MAX_PREVIEW_BYTES", len(content) - 1)
    for name in ("原告证据册.pdf", "其他.pdf", "错误证据册.pdf", "过大证据册.pdf"):
        (case.root / name).write_bytes({
            "错误证据册.pdf": b"?" * len(content), "过大证据册.pdf": content * 2
        }.get(name, content))
    draft = case.post("scan", all=True)
    first = request(case, draft, "原告证据册.pdf", page=2)
    assert first.headers["X-Preview-Pages"] == "2"
    token = first.headers["X-Preview-Id"]
    try:
        assert request(case, draft, "原告证据册.pdf", page=1, preview_id=token).status_code == 200
        assert request(case, draft, "其他.pdf").status_code == 413
        assert request(case, draft, "错误证据册.pdf").status_code == 415
        assert request(case, draft, "过大证据册.pdf").status_code == 413
    finally:
        attachment_preview._forget_pdf(token)


def test_large_content_and_binding_change_are_checked_before_read(case, monkeypatch):
    path = case.add("样本.txt", "12345")
    draft = case.post("scan", all=True)
    monkeypatch.setattr(attachment_preview, "MAX_PREVIEW_BYTES", 4)
    assert request(case, draft, path.name).status_code == 413
    with case.db() as c:
        c.execute("UPDATE case_manager_folder_bindings SET updated_at='changed' WHERE case_id=1")
    assert request(case, draft, path.name).status_code == 409
