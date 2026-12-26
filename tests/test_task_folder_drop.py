"""Only bytes explicitly dropped by the user enter the temporary task tree."""
from io import BytesIO
from pathlib import Path
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from starlette.datastructures import UploadFile

from backend import codex_modes, task_folder_drop, task_local_folders


def upload(name, data=b"sample"):
    return UploadFile(BytesIO(data), filename=name, size=len(data))


class FolderDropTests(unittest.TestCase):
    def test_preserves_tree_same_names_and_order_across_roots(self):
        groups = [dict(name="项目甲", paths=["证据/原件/合同.txt", "证据/附件.EML", "合同.txt"]),
                  dict(name="项目甲", paths=["合同.txt", "摘要.md", "邮件.msg"])]
        uploads = [upload(path.split("/")[-1], bytes([i])) for i, path in
                   enumerate(groups[0]["paths"] + groups[1]["paths"])]
        work, roots = task_folder_drop.stage(groups, uploads)
        self.addCleanup(work.cleanup)
        self.assertEqual(roots, [Path(work.name) / n / "项目甲" for n in ("1", "2")])
        self.assertEqual([(root / path).read_bytes() for root, group in zip(roots, groups)
                          for path in group["paths"]], [bytes([i]) for i in range(6)])
        self.assertTrue(all(not f.file.closed for f in uploads))
        for root, group in zip(roots, groups):
            entries = task_local_folders.scan(root).entries.values()
            self.assertCountEqual([entry.relative for entry in entries], group["paths"])

    def test_rejects_invalid_manifest_and_mismatched_uploads(self):
        group = dict(name="项目", paths=["A.txt"])
        for groups, uploads in [
            (None, []), ([], []), ([None], []), ([dict(name="项目", paths=[])], []),
            ([dict(name="项目", paths="A.txt")], [upload("A.txt")]),
            ([dict(name="项目", paths=[1])], [upload("A.txt")]),
            ([group], []), ([group], [upload("A.txt"), upload("B.txt")]),
            ([group], ["A.txt"]), ([group], [upload("B.txt")]),
            ([group], [upload("子/A.txt")]), ([group], [upload("A.txt", b"")]),
        ]:
            with self.subTest(groups=groups, uploads=uploads), self.assertRaises(HTTPException) as error:
                task_folder_drop.stage(groups, uploads)
            self.assertEqual(error.exception.status_code, 422)

    def test_rejects_unsafe_names_temporary_items_and_unsupported_types(self):
        for bad in ("", ".", "..", ".隐藏", "~$草稿", "a\x00b", "a\nb", "a\x7fb", "C:", r"盘\外",
                    "设备:流", "CON", "lpt1", "结尾.", "结尾 ", "aux.txt", "a*"):
            for name, path in ((bad, "A.txt"), ("项目", bad + "/A.txt")):
                with self.subTest(name=name, path=path), self.assertRaises(HTTPException):
                    task_folder_drop.stage([dict(name=name, paths=[path])], [upload("A.txt")])
        for path in ("/A.txt", "../A.txt", "子//A.txt", "C:/A.txt", r"\\host\dir\A.txt",
                     "子/.隐藏.txt", "子/~$合同.docx", "子/应用.exe", "文件.txt:数据.txt"):
            with self.subTest(path=path), self.assertRaises(HTTPException):
                task_folder_drop.stage([dict(name="项目", paths=[path])], [upload(path.split("/")[-1])])

    def test_duplicate_conflicts_do_not_leave_partial_materials(self):
        for second in ("子/A.txt", "子/a.TXT", "子/A.txt/B.txt", "子"):
            work = codex_modes.workspace()
            self.addCleanup(work.cleanup)
            with self.subTest(second=second), patch.object(codex_modes, "workspace", return_value=work), \
                    self.assertRaises(HTTPException) as error:
                task_folder_drop.stage([dict(name="项目", paths=["子/A.txt", second])],
                                       [upload("A.txt"), upload(second.split("/")[-1])])
            self.assertEqual(error.exception.status_code, 422)
            self.assertFalse(Path(work.name).exists())

    def test_unicode_aliases_and_reparse_points_are_rejected(self):
        with self.assertRaises(HTTPException) as error:
            task_folder_drop.stage([dict(name="项目", paths=["é.txt", "e\u0301.txt"])],
                                   [upload("é.txt"), upload("e\u0301.txt")])
        self.assertEqual(error.exception.status_code, 422)
        lstat = Path.lstat

        def simulated_reparse(path):
            if path.name == "子":
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return lstat(path)

        file = upload("A.txt")
        with patch.object(Path, "lstat", simulated_reparse), self.assertRaises(HTTPException) as error:
            task_folder_drop.stage([dict(name="项目", paths=["子/A.txt"])], [file])
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(file.file.tell(), 0)

    def test_streams_in_chunks_and_hides_disk_errors(self):
        work = codex_modes.workspace()
        self.addCleanup(work.cleanup)
        file = upload("正文.txt")
        reads = []

        def read(size=-1):
            self.assertGreater(size, 0)
            reads.append(size)
            if len(reads) == 1:
                return b"abc"
            raise OSError(work.name)

        with patch.object(codex_modes, "workspace", return_value=work), patch.object(file.file, "read", read), \
                self.assertRaises(HTTPException) as error:
            task_folder_drop.stage([dict(name="项目", paths=["正文.txt"])], [file])
        self.assertEqual(len(reads), 2)
        self.assertNotIn(work.name, error.exception.detail)
        self.assertFalse(Path(work.name).exists())
