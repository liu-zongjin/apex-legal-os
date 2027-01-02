"""Exercise real directory transfers against an anonymous, isolated case."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import case_files


class CaseFileMoveConflicts(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / "目标").mkdir()
        db = sqlite3.connect(":memory:", check_same_thread=False)
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO case_manager_cases VALUES (1)")
        app = FastAPI()
        case_files.register_case_file_routes(app, lambda: db, self.root, parse_file=None, call_ai=None)
        binding = patch.object(case_files, "get_folder_binding", return_value={"real_path": str(self.root)})
        binding.start()
        self.addCleanup(binding.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def write(self, path, data):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)

    def transfer(self, action, paths):
        return self.client.post(
            f"/api/case-manager/cases/1/local-files/{action}",
            json={"paths": paths, "target_directory": "目标"},
        )

    def snapshot(self):
        return {
            path.relative_to(self.root): path.read_bytes() if path.is_file() else None
            for path in self.root.rglob("*")
        }

    def assert_conflict(self, paths, actions=("copy", "move")):
        before = self.snapshot()
        for action in actions:
            with self.subTest(action=action, paths=paths):
                response = self.transfer(action, paths)
                self.assertEqual(response.status_code, 409, response.text)
                self.assertEqual(self.snapshot(), before)

    def test_same_name_from_different_directories_rejects_entire_batch(self):
        paths = ["甲/其他.txt", "甲/同名.txt", "乙/同名.txt"]
        for index, path in enumerate(paths):
            self.write(path, bytes([index]))
        self.assert_conflict(paths)

    def test_windows_separators_case_and_mac_unicode_equivalence(self):
        self.write("甲/EXHIBIT.PDF", b"first")
        self.write("乙/exhibit.pdf", b"second")
        self.assert_conflict([r"甲\EXHIBIT.PDF", r"乙\exhibit.pdf"])
        self.write("甲/Café.txt", b"first")
        self.write("乙/Cafe\u0301.txt", b"second")
        self.assert_conflict(["甲/Café.txt", "乙/Cafe\u0301.txt"])

    def test_preexisting_exact_and_equivalent_names_are_preserved(self):
        self.write("甲/先处理.txt", b"untouched")
        self.write("甲/Report.txt", b"incoming")
        self.write("目标/Report.txt", b"existing")
        self.assert_conflict(["甲/先处理.txt", "甲/Report.txt"])
        self.write("乙/REPORT.TXT", b"another")
        self.assert_conflict(["甲/先处理.txt", "乙/REPORT.TXT"])

    def test_file_and_folder_cannot_share_a_target(self):
        self.write("甲/附件", b"file")
        self.write("乙/附件/说明.txt", b"folder content")
        self.assert_conflict(["甲/附件", "乙/附件"])

    def test_generated_duplicate_name_collides_with_another_selected_item(self):
        self.write("目标/合同.pdf", b"first")
        self.write("甲/合同 副本.pdf", b"second")
        self.assert_conflict(["目标/合同.pdf", "甲/合同 副本.pdf"], actions=("copy",))

    def test_same_directory_copy_keeps_numbered_names(self):
        self.write("目标/合同.pdf", b"original")
        self.write("目标/合同 副本.PDF", b"existing")
        response = self.transfer("copy", ["目标/合同.pdf"])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["items"][0]["path"], "目标/合同 副本 2.pdf")
        self.assertEqual((self.root / "目标/合同 副本 2.pdf").read_bytes(), b"original")
        self.assertEqual((self.root / "目标/合同 副本.PDF").read_bytes(), b"existing")

    def test_child_before_parent_and_repeated_path_transfer_only_once(self):
        for action in ("copy", "move"):
            with self.subTest(action=action):
                folder = f"来源/{action}"
                child = folder + "/证据.txt"
                self.write(child, b"evidence")
                response = self.transfer(action, [child, folder, child])
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(len(response.json()["items"]), 1)
                self.assertEqual((self.root / "目标" / action / "证据.txt").read_bytes(), b"evidence")
                self.assertFalse((self.root / "目标/证据.txt").exists())
                self.assertEqual((self.root / child).exists(), action == "copy")
