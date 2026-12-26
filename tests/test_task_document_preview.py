"""Task-only, in-memory Word previews. No desktop renderer is run by these tests."""
import base64
import hashlib
from io import BytesIO
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from docx import Document
from fastapi import HTTPException
import fitz
from PIL import Image

from backend import codex_modes
from backend import task_document_preview as previewer


class DocumentPreviewTests(unittest.TestCase):
    def setUp(self):
        self.work = codex_modes.workspace()
        self.addCleanup(self.work.cleanup)
        self.path = Path(self.work.name) / "初稿 $(echo test).docx"
        draft = Document()
        draft.add_paragraph("匿名文书")
        draft.add_page_break()
        draft.add_paragraph("第二页")
        draft.save(self.path)
        self.blob = self.path.read_bytes()
        self.run = self.enter_patch("subprocess.run")
        self.enter_patch("backend.task_document_preview._office", return_value=None)
        self.enter_patch("backend.task_document_preview._QUICK_LOOK", Path(self.work.name) / "absent")

    def enter_patch(self, *args, **kwargs):
        context = patch(*args, **kwargs)
        self.addCleanup(context.stop)
        return context.start()

    def quick_look(self):
        self.enter_patch("backend.task_document_preview.sys.platform", "darwin")
        self.enter_patch("backend.task_document_preview._QUICK_LOOK", Path("/usr/bin/qlmanage"))
        self.enter_patch("pathlib.Path.is_file", return_value=True)

    def test_no_renderer_reports_structure_and_snapshot_only(self):
        result = previewer.preview(self.work, self.path.name)
        self.assertEqual(result["preview"], "structure")
        self.assertEqual(result["layout"]["page_breaks"], 1)
        self.assertGreater(result["layout"]["section_twips"][0]["w"], 0)
        self.assertNotIn("image_jpeg", result)
        self.assertNotIn("pages", result)
        self.assertNotIn(self.work.name, str(result))
        self.assertEqual(result["docx_sha256"], hashlib.sha256(self.blob).hexdigest())
        self.run.assert_not_called()

    def test_quicklook_html_is_never_read_or_returned(self):
        self.quick_look()
        roots = []

        def run(args, **options):
            root = options["cwd"]
            roots.append(root)
            self.assertNotEqual(root, self.path.parent)
            self.assertFalse(options.get("shell"))
            self.assertLessEqual(options["timeout"], 15)
            self.assertEqual(args[0], str(Path("/usr/bin/qlmanage")))
            self.assertEqual(args[-3:], ["-o", str(root), str(root / "draft.docx")])
            self.assertEqual((root / "draft.docx").read_bytes(), self.blob)
            if args[1] == "-p":
                folder = root / "draft.docx.qlpreview"
                folder.mkdir()
                (folder / "Preview.html").write_bytes(b"\xff<html>untrusted-html</html>")
            else:
                self.assertEqual(args[1:4], ["-t", "-s", "1600"])
                Image.new("RGB", (32, 40), "white").save(root / "draft.docx.png")

        self.run.side_effect = run
        result = previewer.preview(self.work, self.path.name)
        self.assertEqual(result["preview"], "thumbnail")
        self.assertIn("首页", result["note"])
        self.assertNotIn("pages", result)
        self.assertTrue(base64.b64decode(result["image_jpeg"]).startswith(b"\xff\xd8"))
        self.assertNotIn("untrusted-html", str(result))
        self.assertEqual(previewer.preview(self.work, self.path.name, 2)["preview"], "structure")
        self.assertEqual(self.run.call_count, 3)
        self.assertFalse(any(root.exists() for root in roots))
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_only_last_snapshot_and_page_are_cached_in_this_workspace(self):
        render = self.enter_patch("backend.task_document_preview._render",
                                  return_value={"image_jpeg": "image", "preview": "page"})
        original = previewer.preview(self.work, self.path.name)
        original.pop("image_jpeg")
        self.assertEqual(previewer.preview(self.work, self.path.name).pop("image_jpeg"), "image")
        self.assertEqual(previewer.preview(self.work, self.path.name)["image_jpeg"], "image")
        self.assertEqual(render.call_count, 1)
        previewer.preview(self.work, self.path.name, 2)
        previewer.preview(self.work, self.path.name, 1)
        self.assertEqual(render.call_count, 3)
        changed = Document()
        changed.add_paragraph("另一个版本")
        changed.save(self.path)
        self.assertNotEqual(previewer.preview(self.work, self.path.name)["docx_sha256"], original["docx_sha256"])
        self.assertEqual(render.call_count, 4)
        other = codex_modes.workspace()
        self.addCleanup(other.cleanup)
        (Path(other.name) / self.path.name).write_bytes(self.path.read_bytes())
        previewer.preview(other, self.path.name)
        self.assertEqual(render.call_count, 5)
        self.path.unlink()
        with self.assertRaises(HTTPException):
            previewer.preview(self.work, self.path.name)

    def test_quicklook_pdf_is_used_but_a_linked_output_is_not(self):
        self.quick_look()
        with fitz.open() as doc:
            doc.new_page()
            doc.new_page()
            pdf = doc.tobytes()

        def render(args, **options):
            folder = options["cwd"] / "draft.docx.qlpreview"
            folder.mkdir()
            (folder / "Preview.pdf").write_bytes(pdf)

        self.run.side_effect = render
        result = previewer.preview(self.work, self.path.name, 2)
        self.assertEqual((result["preview"], result["page"], result["pages"]), ("page", 2, 2))
        self.assertEqual(self.run.call_count, 1)

        def link_output(args, **options):
            render(args, **options)
            os.link(options["cwd"] / "draft.docx.qlpreview/Preview.pdf", options["cwd"] / "other.pdf")

        self.run.side_effect = link_output
        replacement = Document()
        replacement.add_paragraph("另一次预览")
        replacement.save(self.path)
        result = previewer.preview(self.work, self.path.name, 2)
        self.assertEqual(result["preview"], "structure")
        self.assertNotIn("image_jpeg", result)

    def test_isolated_office_renders_only_requested_page(self):
        binary = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
        self.enter_patch("backend.task_document_preview._office", return_value=binary)

        def run(args, **options):
            root = options["cwd"]
            profile = root / "profile"
            self.assertEqual(args[:3], [str(binary), "-env:UserInstallation=" + profile.as_uri(), "--headless"])
            self.assertTrue((profile / "user/registrymodifications.xcu").is_file())
            with fitz.open() as pdf:
                pdf.new_page(width=200, height=100)
                pdf.new_page(width=100, height=200)
                pdf.save(root / "draft.pdf")
        self.run.side_effect = run
        result = previewer.preview(self.work, self.path.name, 2)
        self.assertEqual((result["preview"], result["page"], result["pages"]), ("page", 2, 2))
        with Image.open(BytesIO(base64.b64decode(result["image_jpeg"]))) as image:
            self.assertGreater(image.height, image.width)
        self.assertNotIn("image_jpeg", previewer.preview(self.work, self.path.name, 3))

    def test_timeout_does_not_block_delivery_or_leak_paths(self):
        self.quick_look()
        self.run.side_effect = subprocess.TimeoutExpired("/private/local-path", 15)
        result = previewer.preview(self.work, self.path.name)
        self.assertEqual(result["preview"], "structure")
        self.assertNotIn("/private/", str(result))
        self.assertEqual(self.path.read_bytes(), self.blob)

    def test_rejects_inputs_invalid_paths_and_links(self):
        for name in ("input-1.docx", "INPUT-1.docx", "style-only-s.docx", "other.doc"):
            (self.path.parent / name).write_bytes(self.blob)
        for name in ("input-1.docx", "INPUT-1.docx", "style-only-s.docx", "other.doc", "../other.docx", str(self.path)):
            with self.subTest(name=name), self.assertRaises(HTTPException):
                previewer.preview(self.work, name)
        for page in (False, -1, 0, 4.5, "1", 2001):
            with self.subTest(page=page), self.assertRaises(HTTPException):
                previewer.preview(self.work, self.path.name, page)
        linked = self.path.parent / "link.docx"
        os.link(self.path, linked)
        with self.assertRaises(HTTPException):
            previewer.preview(self.work, linked.name)
        if os.name != "nt":
            linked.unlink()
            linked.symlink_to(self.path)
            with self.assertRaises(HTTPException):
                previewer.preview(self.work, linked.name)
        self.run.assert_not_called()

    def test_no_renderer_for_external_or_active_content(self):
        self.quick_look()
        xml = b'<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">%s</w:hdr>'
        cases = {
            "word/vbaProject.bin": b"macro",
            "word/_rels/header1.xml.rels": b'<Relationships><Relationship TargetMode="External" Target="https://example.invalid"/></Relationships>',
            "word/header1.xml": xml % b'<w:fldSimple w:instr="INCLUDETEXT file:example"/>',
            "word/footer1.xml": xml % b'<w:instrText>DD</w:instrText><w:instrText>EAUTO</w:instrText>',
            "word/header2.xml": xml % b'<w:altChunk/>',
            "word/header3.xml": xml % b'<w:p w:href="file:///sample"/>',
            "word/header4.xml": xml % b'<w:p xml:base="https://example.invalid/"/>',
            "../escape.xml": b"<entry/>",
        }
        for name, data in cases.items():
            package = BytesIO(self.blob)
            with ZipFile(package, "a") as archive:
                archive.writestr(name, data)
            self.path.write_bytes(package.getvalue())
            with self.subTest(name=name), self.assertRaises(HTTPException):
                previewer.preview(self.work, self.path.name)
        self.path.write_bytes(b"invalid")
        with self.assertRaises(HTTPException):
            previewer.preview(self.work, self.path.name)
        self.run.assert_not_called()
