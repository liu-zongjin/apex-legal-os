"""DOC originals stay bound to the user's selection throughout filing review."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from docx import Document
from fastapi import HTTPException

from backend import codex_modes, task_documents, workbuddy_filing


def converted(heading):
    document = Document()
    document.add_paragraph(heading)
    document.add_paragraph("事实与理由\n示例公司未履行付款义务。\n此致\n示例法院")
    output = BytesIO()
    document.save(output)
    return output.getvalue()


class FilingDocTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.original = self.root / "材料.DOC"
        self.data = b"legacy Word fixture"
        self.original.write_bytes(self.data)
        self.source = dict(folder=str(self.root), type="auto")

    def prepare(self, whole):
        manifest = workbuddy_filing.inventory(None, self.source)
        self.assertIn(self.original.name, [item["name"] for item in manifest["items"]])
        source = dict(self.source, keys=[row["key"] for row in manifest["items"]])
        return workbuddy_filing.prepare(None, source, None, whole=whole)

    def test_detects_pleading_and_preserves_original_in_both_modes(self):
        for heading, kind, category in (("民事起诉状", "civil", "complaint"),
                                        ("强制执行申请书", "execution", "execution_application")):
            for whole in (True, False):
                with self.subTest(heading=heading, whole=whole), \
                        patch("backend.task_legacy_doc.convert_doc", return_value=converted(heading)) as convert:
                    pages, filing = self.prepare(whole)
                    convert.assert_called_once_with(self.data)
                    self.assertEqual(filing["type"], kind)
                    self.assertEqual(filing["pleadings"], {1: kind})
                    self.assertEqual(pages[0]["filename"], self.original.name)
                    draft = dict(facts=dict(court_name="示例法院"),
                                 materials=[dict(file_id=1, category=category, selected=True)])
                    facts, materials, _ = workbuddy_filing.checked_draft(dict(filing=filing, pages=pages), draft)
                    self.assertEqual(materials[0]["path"], str(self.original))
                    if kind == "execution":
                        self.assertEqual(facts["execution_reason"], "示例公司未履行付款义务。")
                    if whole:
                        work = codex_modes.workspace()
                        self.addCleanup(work.cleanup)
                        item, = task_documents.copies(work, [], filing, absolute=True)
                        copy = Path(item["workspace_file"])
                        self.assertEqual(copy.suffix, ".doc")
                        self.assertEqual(copy.read_bytes(), self.data)
                    self.assertEqual(self.original.read_bytes(), self.data)
                    self.assertEqual(list(self.root.iterdir()), [self.original])

    def test_execution_basis_is_retained_without_converting_it(self):
        (self.root / "1-民事判决书.doc").write_bytes(b"upload only")
        with patch("backend.task_legacy_doc.convert_doc", return_value=converted("强制执行申请书")) as convert:
            pages, filing = self.prepare(True)
        convert.assert_called_once_with(self.data)
        self.assertEqual(filing["basis_attachments"], [1])
        self.assertEqual([page["file_id"] for page in pages], [2])

    def test_invalid_doc_is_rejected(self):
        with self.assertRaises(HTTPException) as error:
            self.prepare(True)
        self.assertEqual(error.exception.status_code, 422)
        self.assertIn("DOC", error.exception.detail)

    def test_replacement_during_conversion_invalidates_selection(self):
        def replace(data):
            self.original.write_bytes(b"changed")
            return converted("民事起诉状")

        with patch("backend.task_legacy_doc.convert_doc", side_effect=replace), \
                self.assertRaises(HTTPException) as error:
            self.prepare(True)
        self.assertEqual(error.exception.status_code, 409)
