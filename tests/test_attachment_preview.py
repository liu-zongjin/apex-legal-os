"""Shared preview behavior with in-memory, anonymous documents."""
from io import BytesIO
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import fitz
from docx import Document
from fastapi import HTTPException
from openpyxl import Workbook

from backend import attachment_preview as preview


class AttachmentPreviewTests(IsolatedAsyncioTestCase):
    async def test_office_documents_are_inert_text_including_tables(self):
        doc = Document()
        doc.add_paragraph("<b>示例</b>")
        doc.add_table(rows=1, cols=1).cell(0, 0).text = "附表"
        book = Workbook()
        book.active.append(["项目", 123])
        for filename, document, expected in (("正文.DOCX", doc, "<b>示例</b>\n\n附表"),
                                              ("表格.xlsx", book, "项目\t123")):
            result = BytesIO()
            document.save(result)
            response = await preview.preview_response(("test",), filename, result.getvalue())
            self.assertIn(expected, response.body.decode())
            self.assertEqual(response.media_type, "text/plain")
            self.assertEqual(response.headers["x-content-type-options"], "nosniff")
            self.assertIn("no-store", response.headers["cache-control"])

    async def test_unsupported_fake_and_empty_files_are_never_embedded(self):
        for name, data, code in (("伪装.pdf", b"<html>redirect</html>", 415),
                                 ("矢量.svg", b"<svg onload='alert()'/>", 415),
                                 ("空文件.pdf", b"", 422), ("无效.docx", b"PK", 422)):
            with self.subTest(name=name), self.assertRaises(HTTPException) as caught:
                await preview.preview_response(("test",), name, data)
            self.assertEqual(caught.exception.status_code, code)

    async def test_pdf_without_extension_rejects_wrong_pages_and_expires(self):
        import asyncio

        with fitz.open() as doc:
            doc.new_page(width=72, height=72)
            doc.new_page(width=72, height=72)
            data = doc.tobytes()
        scope = ("court", "example", 123)
        with patch.object(preview, "_PDF_TTL", 0):
            first = await preview.preview_response(scope, "无后缀文书", data)
        self.assertEqual(first.media_type, "image/png")
        self.assertNotIn("content-disposition", first.headers)
        await asyncio.sleep(0.01)
        with self.assertRaises(HTTPException) as stale:
            await preview.preview_page(scope, first.headers["x-preview-id"], 2)
        self.assertEqual(stale.exception.status_code, 410)
        with self.assertRaises(HTTPException) as invalid:
            await preview.preview_response(scope, "文书.pdf", data, page=3)
        self.assertEqual(invalid.exception.status_code, 422)
