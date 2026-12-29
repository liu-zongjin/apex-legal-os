"""Anonymous in-process editor API tests. Never launch local office applications."""
from base64 import b64decode
from io import BytesIO
import os
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient
import fitz

from backend import document_editor as editor
from backend import document_fonts
from backend import document_preview_local as preview


def _sfnt(family, english, *, base=0, signature=b"\x00\x01\x00\x00", weight=400, italic=False, han=False):
    """Minimal name and OS/2 tables with absolute offsets, also usable in a TTC."""
    en, zh = english.encode("utf-16-be"), family.encode("utf-16-be")
    names = (pack(">3H", 0, 2, 30) + pack(">6H", 3, 1, 0x409, 1, len(en), 0)
             + pack(">6H", 3, 1, 0x804, 16, len(zh), len(en)) + en + zh)
    metrics = pack(">4xH40xI12xH", weight, 1 << 27 if han else 0, italic)
    return (pack(">4sH6x", signature, 2) + pack(">4sIII", b"name", 0, base + 44, len(names))
            + pack(">4sIII", b"OS/2", 0, base + 44 + len(names), len(metrics)) + names + metrics)


class DocumentEditorTests(unittest.TestCase):
    def setUp(self):
        self.origin = "http://127.0.0.1:17650"
        self.headers = {"X-Stella-Tasks": "1", "Origin": self.origin}
        self.app = FastAPI()
        self.app.include_router(editor.create_router())
        self.client = TestClient(self.app, base_url=self.origin, client=("127.0.0.1", 50123))
        self.addCleanup(self.client.close)
        self.base = "/api/document-editor/"
        self.pdf = self.mock(preview, "render_pdf", return_value=(b"%PDF-fixture", "LibreOffice"))
        self.open = self.mock(preview, "open_wps_copy", return_value=None)
        self.word = self.mock(preview, "open_word_copy", return_value=None)
        self.apps = self.mock(preview, "office_apps", return_value=["word", "wps"])
        self.mock(preview, "run_desktop", side_effect=AssertionError("unexpected desktop launch"))
        self.mock(preview.renderer, "_run", side_effect=AssertionError("unexpected renderer launch"))
        data = BytesIO()
        doc = Document()
        doc.add_paragraph("用于测试的虚构文书。")
        doc.save(data)
        self.blob = data.getvalue()

    def mock(self, target, name, **kwargs):
        context = patch.object(target, name, **kwargs)
        self.addCleanup(context.stop)
        return context.start()

    def check(self, response, status):
        self.assertEqual(response.status_code, status)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")

    def test_read_and_write_require_local_stella_context(self):
        for headers in ({}, {"Origin": self.origin}, {**self.headers, "Origin": "https://example.invalid"},
                        {**self.headers, "Sec-Fetch-Site": "cross-site"},
                        {**self.headers, "X-Forwarded-For": "127.0.0.1"}):
            for path in ("fonts", "fonts/0"):
                self.check(self.client.get(self.base + path, headers=headers), 403)
            for path in ("preview", "wps", "word", "page/1", "layout-check", "print"):
                self.check(self.client.post(self.base + path, content=self.blob, headers=headers), 403)
        self.check(self.client.post(self.base + "wps", content=self.blob, headers={"X-Stella-Tasks": "1"}), 403)
        with TestClient(self.app, base_url=self.origin, client=("192.0.2.1", 50123)) as remote:
            self.check(remote.get(self.base + "fonts", headers=self.headers), 403)
            self.check(remote.post(self.base + "word", content=self.blob, headers=self.headers), 403)
        self.apps.assert_not_called()
        self.pdf.assert_not_called()
        self.open.assert_not_called()
        self.word.assert_not_called()

    def test_only_available_named_local_fonts_and_no_paths(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            font = b"\x00\x01\x00\x00" + bytes(20)
            (root / "ok.ttf").write_bytes(font)
            (root / "bad.ttf").write_bytes(b"not a font file")
            (root / "big.ttf").write_bytes(font + b"xx")
            (root / "other.ttf").write_bytes(font)
            self.mock(editor, "MAX_FONT", new=len(font))
            sources = {
                0: editor._Font("测试字体", 400, root / "ok.ttf", ("Alias",)),
                1: editor._Font("缺失", 400, root / "missing.ttf"),
                2: editor._Font("非字体", 400, root / "bad.ttf"),
                3: editor._Font("超限", 400, root / "big.ttf"),
            }
            self.mock(editor, "_fixed_font_sources", return_value=sources)
            self.mock(document_fonts, "_directories", return_value=[])
            result = self.client.get(self.base + "fonts", headers={"X-Stella-Tasks": "1"})
            self.check(result, 200)
            self.assertEqual(result.json(), {
                "fonts": [{"i": 0, "family": "测试字体", "weight": 400, "alias": ["Alias"]}],
                "office_apps": ["word", "wps"],
            })
            result = self.client.get(self.base + "fonts/0", headers=self.headers)
            self.check(result, 200)
            self.assertEqual(result.headers["content-type"], "font/ttf")
            self.assertEqual(result.content, font)
            (root / "ok.ttf").unlink()
            for i in ("0", "1", "2", "3", "-1", "00", "other.ttf", "9999"):
                result = self.client.get(self.base + "fonts/" + i, headers=self.headers)
                self.check(result, 404)
                self.assertNotIn(folder, result.text)

    def test_windows_fixed_id_and_missing_family_metadata(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ, WINDIR=folder, LOCALAPPDATA=folder,
                                                         ProgramFiles=folder, **{"ProgramFiles(x86)": folder}):
            self.mock(editor, "sys", new=SimpleNamespace(platform="win32"))
            directory = Path(folder) / "Fonts"
            directory.mkdir()
            collection = b"ttcf" + bytes(24)
            (directory / "simsun.ttc").write_bytes(collection)
            (directory / "unlisted.ttf").write_bytes(b"true" + bytes(24))
            result = self.client.get(self.base + "fonts", headers=self.headers)
            self.check(result, 200)
            self.assertEqual(result.json()["fonts"], [{"i": 5, "family": "宋体", "weight": 400, "alias": ["SimSun"]}])
            result = self.client.get(self.base + "fonts/5", headers=self.headers)
            self.check(result, 200)
            self.assertEqual(result.headers["content-type"], "font/collection")
            self.assertEqual(result.content, collection)

    def test_installed_user_system_and_wps_fonts_support_otf_ttc_and_stable_ids(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ, WINDIR=folder, LOCALAPPDATA=folder,
                                                         ProgramFiles=folder, **{"ProgramFiles(x86)": folder}):
            self.mock(editor, "sys", new=SimpleNamespace(platform="win32"))
            system = Path(folder) / "Fonts"
            user = Path(folder) / "Microsoft/Windows/Fonts"
            wps = Path(folder) / "Kingsoft/WPS Office/1.2.3/office6/fonts"
            for directory in (user, system, wps):
                directory.mkdir(parents=True)
            first = _sfnt("宋体", "SimSun", base=20)
            second = _sfnt("新宋体", "NSimSun", base=20 + len(first), weight=700, italic=True)
            collection = pack(">4s4I", b"ttcf", 65536, 2, 20, 20 + len(first)) + first + second
            (system / "simsun.ttc").write_bytes(collection)
            otf = _sfnt("个人字体", "Fixture Sans", signature=b"OTTO")
            personal = user / "private-filename.OTF"
            personal.write_bytes(otf)
            (wps / "other.ttf").write_bytes(_sfnt("办公字体", "Office"))
            (user / "bad.ttf").write_bytes(b"ttcf" + b"\xff" * 64)
            (user / "path.ttf").write_bytes(_sfnt("/secret/path", "C:\\secret"))
            (user / "private.txt").write_bytes(_sfnt("无关文件", "Unrelated"))
            result = self.client.get(self.base + "fonts", headers=self.headers)
            self.check(result, 200)
            self.assertNotIn(folder, result.text)
            self.assertNotIn("private-filename", result.text)
            faces = {row["family"]: row for row in result.json()["fonts"]}
            self.assertEqual(set(faces), {"宋体", "新宋体", "个人字体", "办公字体"})
            self.assertEqual(faces["宋体"]["i"], 5)
            face = faces["新宋体"]
            self.assertEqual((face["weight"], face["style"], face["faceIndex"]), (700, "italic", 1))
            result = self.client.get(self.base + f"fonts/{face['i']}", headers=self.headers)
            self.assertEqual(result.content, collection)
            self.assertEqual(faces["个人字体"]["alias"], ["Fixture Sans"])
            key = faces["个人字体"]["i"]
            self.assertTrue(8 < key < 2 ** 53)
            (user / "a.ttf").write_bytes(_sfnt("新增字体", "Added"))
            result = self.client.get(self.base + f"fonts/{key}", headers=self.headers)
            self.assertEqual(result.headers["content-type"], "font/otf")
            self.assertEqual(result.content, otf)
            personal.unlink()
            self.check(self.client.get(self.base + f"fonts/{key}", headers=self.headers), 404)

    def test_han_character_coverage_is_independent_of_family_spelling(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            fixed = directory / "fixed.ttf"
            fixed.write_bytes(_sfnt("Example", "Example", han=True))
            (directory / "other.ttf").write_bytes(_sfnt("Other", "Other", han=True))
            (directory / "latin.ttf").write_bytes(_sfnt("Latin", "Latin"))
            self.mock(editor, "_fixed_font_sources", return_value={0: editor._Font("Example", 400, fixed)})
            self.mock(document_fonts, "_directories", return_value=[directory])
            faces = self.client.get(self.base + "fonts", headers=self.headers).json()["fonts"]
            self.assertEqual({row["family"] for row in faces if row.get("hasHan")}, {"Example", "Other"})

    def test_same_face_localized_names_are_not_reported_as_wps_replacements(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            wps = directory / "wps.ttf"
            wps.write_bytes(_sfnt("仿宋-简", "FangS-SC"))
            self.mock(editor, "_fixed_font_sources", return_value={
                1: editor._Font("仿宋-简", 400, wps, ("FangS-SC", "仿宋", "FangSong")),
            })
            self.mock(document_fonts, "_directories", return_value=[directory])
            result = self.client.get(self.base + "fonts", headers=self.headers)
            self.assertEqual(result.json()["fonts"], [
                {"i": 1, "family": "仿宋-简", "weight": 400, "alias": ["FangS-SC", "仿宋", "FangSong"],
                 "fallbackAliases": ["仿宋", "FangSong"]},
            ])
            (directory / "real.ttf").write_bytes(_sfnt("仿宋", "FangSong"))
            result = self.client.get(self.base + "fonts", headers=self.headers)
            faces = {row["family"]: row for row in result.json()["fonts"]}
            self.assertEqual(faces["仿宋-简"]["alias"], ["FangS-SC"])
            self.assertEqual(faces["仿宋"]["alias"], ["FangSong"])
            self.assertTrue(all("fallbackAliases" not in face for face in faces.values()))

    def test_prefer_installed_family_over_fallback_and_limit_downloads(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            fallback = directory / "fallback.ttf"
            fallback.write_bytes(_sfnt("书宋-简", "ShuS-SC"))
            nested = directory / "Microsoft"
            nested.mkdir()
            (nested / "installed.ttf").write_bytes(_sfnt("宋体", "SimSun"))
            (directory / "large.ttf").write_bytes(_sfnt("本机大字体", "Large") + bytes(512))
            (directory / "oversized.ttf").write_bytes(_sfnt("超限", "Too Large") + bytes(1024))
            self.mock(editor, "MAX_FONT", new=256)
            self.mock(document_fonts, "MAX_CATALOG_BYTES", new=768)
            self.mock(editor, "_fixed_font_sources", return_value={
                5: editor._Font("书宋-简", 400, fallback, ("宋体", "SimSun")),
            })
            self.mock(document_fonts, "_directories", return_value=[directory])
            result = self.client.get(self.base + "fonts", headers=self.headers)
            faces = {row["family"]: row for row in result.json()["fonts"]}
            self.assertEqual(set(faces), {"宋体", "书宋-简", "本机大字体"})
            self.assertEqual(faces["书宋-简"]["alias"], ["ShuS-SC"])
            self.assertEqual(faces["宋体"]["alias"], ["SimSun"])
            large = faces["本机大字体"]
            self.assertTrue(large["localOnly"])
            self.check(self.client.get(self.base + f"fonts/{large['i']}", headers=self.headers), 404)

    @unittest.skipIf(os.name == "nt", "Windows symlink creation may require elevation")
    def test_installed_fonts_skip_symlinked_files_and_subdirectories(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder) / "Fonts"
            other = Path(folder) / "outside"
            directory.mkdir()
            other.mkdir()
            file = other / "outside.ttf"
            file.write_bytes(_sfnt("非字体目录", "Outside"))
            (directory / "link.ttf").symlink_to(file)
            (directory / "folder").symlink_to(other, target_is_directory=True)
            self.mock(editor, "_fixed_font_sources", return_value={})
            self.mock(document_fonts, "_directories", return_value=[directory])
            result = self.client.get(self.base + "fonts", headers=self.headers)
            self.assertEqual(result.json(), {"fonts": [], "office_apps": ["word", "wps"]})

    def test_editor_print_is_office_independent_and_checks_pagination(self):
        from backend import editor_paper

        with fitz.open() as document:
            document.new_page()
            pdf = document.tobytes()
        info = {"signature": "a" * 64, "pages": 1}
        paint = self.mock(editor_paper, "render_paper", return_value=(pdf, info))
        headers = {**self.headers, "X-Stella-Paper": "article", "X-Stella-Expected": info["signature"],
                   "X-Stella-Display": "all-markup", "X-Stella-Markup": '{"insertions":{"mark":"bold"}}'}
        def request(blob=None, **values):
            return self.client.post(self.base + "preview", content=blob or self.blob, headers={**headers, **values})

        for key, bad in [("Paper", "other"), ("Expected", "a"), ("Display", "wrong"), ("Markup", "[]")]:
            self.check(request(**{"X-Stella-" + key: bad}), 422)
        self.check(request(b"broken"), 422)
        paint.assert_not_called()
        response = request()
        self.check(response, 200)
        self.assertEqual(response.content, pdf)
        self.assertEqual(response.headers["x-preview-engine"], "Stella")
        self.assertEqual(response.headers["x-preview-ticket"], editor._ticket(pdf))
        self.assertEqual(response.headers["x-stella-signature"], headers["X-Stella-Expected"])
        paint.assert_called_once_with(self.blob, article=True, display="all-markup",
                                      markup={"insertions": {"mark": "bold"}})
        self.check(request(**{"X-Stella-Expected": "b" * 64}), 422)
        info["pages"] = 2
        self.check(request(), 422)
        self.pdf.assert_not_called()

    def test_snapshot_uses_binary_body_and_reports_engine(self):
        result = self.client.post(self.base + "preview", content=self.blob, headers=self.headers)
        self.check(result, 200)
        self.assertEqual(result.content, b"%PDF-fixture")
        self.assertEqual(result.headers["content-type"], "application/pdf")
        self.assertEqual(result.headers["x-preview-engine"], "LibreOffice")
        self.assertRegex(result.headers["x-preview-ticket"], r"^[0-9a-f]{64}$")
        self.pdf.assert_called_once_with(self.blob)
        self.open.assert_not_called()
        result = self.client.post(self.base + "wps", content=self.blob, headers=self.headers)
        self.check(result, 200)
        self.assertEqual(result.json(), {"ok": True})
        self.assertNotIn("x-preview-ticket", result.headers)
        self.open.assert_called_once_with(self.blob)
        self.word.assert_not_called()

    def test_word_opens_only_the_requested_copy_without_fallback(self):
        result = self.client.post(self.base + "word?app=wps&path=other", content=self.blob, headers=self.headers)
        self.check(result, 200)
        self.assertEqual(result.json(), {"ok": True})
        self.word.assert_called_once_with(self.blob)
        self.word.side_effect = ValueError("本机未找到 Microsoft Word，请导出 DOCX 后核对。")
        result = self.client.post(self.base + "word", content=self.blob, headers=self.headers)
        self.check(result, 422)
        self.assertIn("Microsoft Word", result.json()["detail"])
        self.open.assert_not_called()
        self.pdf.assert_not_called()

    def preview_page_request(self, pdf=None):
        if pdf is None:
            with fitz.open() as doc:
                doc.new_page(width=180, height=240)
                doc.new_page(width=240, height=180)
                pdf = doc.tobytes()
        self.pdf.return_value = (pdf, "WPS")
        result = self.client.post(self.base + "preview", content=self.blob, headers=self.headers)
        self.check(result, 200)
        return result.content, {**self.headers, "Content-Type": "application/pdf",
                                "X-Preview-Ticket": result.headers["x-preview-ticket"]}

    def test_layout_checks_use_the_same_proof_and_do_not_open_a_window(self):
        with fitz.open() as doc:
            doc.new_page(width=180, height=240).insert_text((16, 40), "test line")
            doc[0].insert_text((16, 72), "测试段落", fontname="china-s")
            doc.new_page(width=240, height=180)
            pdf, headers = self.preview_page_request(doc.tobytes())
        result = self.client.post(self.base + "layout-check", content=pdf, headers=headers)
        self.check(result, 200)
        self.assertEqual(result.json()["total"], 2)
        pages = result.json()["pages"]
        self.assertEqual(pages[0]["rows"][0][:2], ["test line", 16])
        self.assertEqual(pages[0]["rows"][0][5], [])
        self.assertEqual(pages[0]["rows"][1][0], "测试段落")
        self.assertTrue(pages[0]["rows"][1][5])
        self.assertEqual(pages[1], {"width": 240, "height": 180, "rows": []})
        self.pdf.assert_called_once_with(self.blob)
        self.open.assert_not_called()
        self.word.assert_not_called()

    def test_preview_ticket_allows_turning_pages_without_reconversion(self):
        pdf, headers = self.preview_page_request()
        for page in (2, 1):
            result = self.client.post(self.base + f"page/{page}", content=pdf, headers=headers)
            self.check(result, 200)
            data = result.json()
            self.assertEqual((data["preview"], data["page"], data["pages"]), ("page", page, 2))
            self.assertTrue(b64decode(data["image_jpeg"], validate=True).startswith(b"\xff\xd8"))
        self.pdf.assert_called_once_with(self.blob)
        self.open.assert_not_called()

    def test_print_panel_uses_only_the_verified_preview_and_prevents_duplicates(self):
        pdf, headers = self.preview_page_request()
        self.mock(preview, "sys", new=SimpleNamespace(platform="darwin"))
        launch = self.mock(preview, "run_desktop", return_value=SimpleNamespace(stdout=b"cancelled\n"))
        with preview._PRINT_PANEL:
            self.check(self.client.post(self.base + "print", content=pdf, headers=headers), 422)
        launch.assert_not_called()
        for answer in ("cancelled", "submitted"):
            launch.return_value.stdout = answer.encode() + b"\n"
            result = self.client.post(self.base + "print", content=pdf, headers=headers)
            self.check(result, 200)
            self.assertEqual(result.json(), {"submitted": answer == "submitted"})
            self.assertEqual(launch.call_args.kwargs["input"], pdf)
            self.assertEqual(launch.call_args.args[0][:4], ["/usr/bin/osascript", "-l", "JavaScript", "-e"])
        self.assertEqual(launch.call_count, 2)
        self.pdf.assert_called_once_with(self.blob)

    def test_page_rejects_a_changed_or_unauthorized_pdf_before_parsing(self):
        pdf, headers = self.preview_page_request()
        page = self.mock(preview.renderer, "_page", side_effect=AssertionError("untrusted PDF reached parser"))
        for content, request_headers, status in (
            (pdf, {**self.headers, "Content-Type": "application/pdf"}, 403),
            (pdf, {**headers, "X-Preview-Ticket": "0" * 64}, 403),
            (pdf + b" ", headers, 403),
            (pdf, {**headers, "Content-Type": "text/plain"}, 415),
            (pdf, {**headers, "Origin": "https://example.invalid"}, 403),
            (pdf, {**headers, "Content-Length": str(len(pdf) + 1)}, 400),
        ):
            for path in ("page/1", "layout-check", "print"):
                result = self.client.post(self.base + path, content=content, headers=request_headers)
                self.check(result, status)
        self.mock(editor, "_PREVIEW_KEY", new=b"new process")
        for path in ("page/1", "print"):
            self.check(self.client.post(self.base + path, content=pdf, headers=headers), 403)
        self.mock(editor, "MAX_PDF", new=8)
        for path in ("page/1", "print"):
            for content in (pdf, iter((b"123", b"456789"))):
                self.check(self.client.post(self.base + path, content=content, headers=headers), 413)
        page.assert_not_called()

    def test_page_rejects_invalid_numbers_damaged_and_unrenderable_output(self):
        pdf, headers = self.preview_page_request()
        for number in ("0", "-1", "3", "01", "2001", "1.0", "not-a-page"):
            result = self.client.post(self.base + "page/" + number, content=pdf, headers=headers)
            self.check(result, 422)
        damaged, ticket = self.preview_page_request(b"%PDF-damaged")
        self.check(self.client.post(self.base + "page/1", content=damaged, headers=ticket), 422)
        self.mock(preview.renderer, "_page", side_effect=RuntimeError("/private/stella/draft.pdf"))
        result = self.client.post(self.base + "page/1", content=pdf, headers=headers)
        self.check(result, 422)
        self.assertNotIn("draft.pdf", result.text)

    def test_size_is_enforced_even_for_chunked_or_incomplete_data(self):
        self.mock(editor, "MAX_DOCX", new=8)
        for path in ("preview", "wps", "word"):
            for content, headers, status in [
                (b"", {}, 400), (b"123", {"Content-Length": "abc"}, 400),
                (b"123", {"Content-Length": "5"}, 400),
                (b"123456789", {}, 413),
                (iter((b"1234", b"56789")), {}, 413),
            ]:
                result = self.client.post(self.base + path, content=content, headers={**self.headers, **headers})
                self.check(result, status)
        self.open.assert_not_called()
        self.word.assert_not_called()
        self.pdf.assert_not_called()

    def test_rejected_snapshot_does_not_leak_paths(self):
        self.pdf.side_effect = ValueError("无法安全读取文书。")
        result = self.client.post(self.base + "preview", content=b"broken", headers=self.headers)
        self.check(result, 422)
        self.assertEqual(result.json()["detail"], "无法安全读取文书。")
        self.open.side_effect = OSError("/private/fixture.docx")
        result = self.client.post(self.base + "wps", content=self.blob, headers=self.headers)
        self.check(result, 503)
        self.assertNotIn("fixture", result.text)
