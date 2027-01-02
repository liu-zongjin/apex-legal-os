"""Real filesystem checks, confined to a temporary anonymous case and database."""

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from backend import case_automation as automation, folder_organizer_io as disk
from backend.case_files import _ensure_schema as ensure_indexes
from backend.case_workflows import CaseWorkflowService


class PowerLoss(BaseException):
    pass


class OrganizerIOTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.root = self.home / "虚构案卷"
        self.copy = self.home / "独立副本"
        self.root.mkdir()
        self.copy.mkdir()
        with self.db() as c:
            c.execute("CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT)")
            c.executemany("INSERT INTO case_manager_cases VALUES (?,?)", [(1, "示例甲"), (2, "示例乙")])
        automation.ensure_case_automation_schema(self.db)
        automation.bind_case_folder(self.db, 1, str(self.root), self.root, self.root.stat())
        with self.db() as c:
            disk.ensure_schema(c)
        self.args = self.db, 1, "batch", self.root

    def db(self):
        c = sqlite3.connect(self.home / "fixture.db")
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        return c

    def item(self, name="合同.txt", dst="材料/合同.txt", content=b"example"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return dict(id=name, src=name, dst=dst, version=disk._version(path.stat()))

    def parent_ids(self, items):
        paths = (self.root / item[k] for item in items for k in ("src", "dst"))
        return {
            str(p): disk._identity(p.stat()) if p.exists() else None
            for path in paths for p in path.parents if self.root in p.parents
        }

    def test_cleanup_only_touches_empty_verified_source_ancestors(self):
        items = [self.item(f"{parent}/甲.txt", f"归类/{i}.txt") for i, parent in enumerate(
            ["可清理/内部", "保留", "保留隐藏", "含其他子目录", "被替换", "#Stella短信电子送达", "伪缓存"]
        )]
        (self.root / "保留/用户文件").touch()
        (self.root / "保留隐藏/.用户文件").touch()
        (self.root / "含其他子目录/原有空目录").mkdir()
        (self.root / "伪缓存/.DS_Store").write_bytes(b"personal")
        def replace(done, total):
            if done == total:
                (self.root / "被替换").rename(self.root / "移走")
                (self.root / "被替换").mkdir()
        report = disk.execute(*self.args, items, parents=self.parent_ids(items), progress=replace)
        self.assertEqual(report["cleaned"], 2)
        self.assertFalse((self.root / "可清理").exists())
        self.assertTrue(all((self.root / item["src"]).parent.exists() for item in items[1:]))
        self.assertEqual((self.root / "伪缓存/.DS_Store").read_bytes(), b"personal")
        (self.root / "可清理").mkdir()
        self.assertEqual(disk.undo(*self.args)["status"], "partial")
        self.assertFalse((self.root / items[0]["src"]).exists())
        self.assertTrue((self.root / items[0]["dst"]).is_file())
        (self.root / "可清理").rmdir()
        disk.undo(*self.args)
        self.assertEqual((self.root / items[0]["src"]).read_bytes(), b"example")

    @unittest.skipUnless(sys.platform == "darwin", "Finder")
    def test_finder_cache_and_untouched_tags(self):
        items = [self.item(f"{name}/文件.txt", f"归类/{name}.txt") for name in ("旧目录", "有标签")]
        (self.root / "旧目录/.DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1" + bytes(6136))
        with patch("backend.case_files._finder_tags_for_path", side_effect=lambda p: ["红色"] if p.name == "有标签" else []):
            report = disk.execute(*self.args, items, parents=self.parent_ids(items))
        self.assertEqual(report["cleaned"], 1)
        self.assertFalse((self.root / "旧目录").exists())
        self.assertTrue((self.root / "有标签").exists())
        self.assertEqual(disk.undo(*self.args)["status"], "undone")
        self.assertTrue((self.root / "旧目录/文件.txt").is_file())

    def test_crash_after_removing_source_parent_preserves_undo(self):
        items = [self.item("原位置/附件/文件.txt")]
        real = os.rmdir
        def crash(*args, **kwargs):
            real(*args, **kwargs)
            raise PowerLoss()
        with self.assertRaises(PowerLoss), patch.object(os, "rmdir", side_effect=crash):
            disk.execute(*self.args, items, parents=self.parent_ids(items))
        self.assertFalse((self.root / "原位置/附件").exists())
        self.assertEqual(disk.undo(*self.args)["status"], "undone")
        self.assertEqual((self.root / items[0]["src"]).read_bytes(), b"example")

    def test_move_twice_then_undo_both_batches(self):
        first = self.item("收件/原材料.txt", "一审/证据/文件.txt")
        disk.execute(*self.args, [first], parents=self.parent_ids([first]))
        second = dict(first, src=first["dst"], dst="二审/补充/文件.txt")
        args = self.db, 1, "second", self.root
        disk.execute(*args, [second], parents=self.parent_ids([second]))
        self.assertFalse((self.root / "一审").exists())
        with self.assertRaises(HTTPException):
            disk.undo(*self.args)
        self.assertEqual(disk.undo(*args)["status"], "undone")
        self.assertTrue((self.root / first["dst"]).is_file())
        self.assertEqual(disk.undo(*self.args)["status"], "undone")
        self.assertFalse((self.root / "一审").exists())
        self.assertEqual((self.root / first["src"]).read_bytes(), b"example")

    def test_shared_source_in_two_moves_and_reused_name(self):
        first = self.item("旧卷/一.txt", "卷一/一.txt")
        second = self.item("旧卷/二.txt", "卷二/二.txt")
        disk.execute(*self.args, [first], parents=self.parent_ids([first]))
        args = self.db, 1, "second", self.root
        disk.execute(*args, [second], parents=self.parent_ids([second]))
        self.assertFalse((self.root / "旧卷").exists())
        (self.root / "旧卷").mkdir()
        self.assertEqual(disk.undo(*args)["status"], "partial")
        self.assertEqual(list((self.root / "旧卷").iterdir()), [])
        (self.root / "旧卷").rmdir()
        self.assertEqual(disk.undo(*args)["status"], "undone")
        self.assertEqual(disk.undo(*self.args)["status"], "undone")
        self.assertEqual(sorted(p.name for p in (self.root / "旧卷").iterdir()), ["一.txt", "二.txt"])

    def test_move_updates_live_references_and_resolves_historical_sources_through_undo(self):
        ensure_indexes(self.db)
        stored = automation.store_case_file(self.db, 1, "mail_material", "函件_%.txt", b"material")
        original = Path(stored["absolute_path"])
        relative = original.relative_to(self.root).as_posix()
        item = dict(id="f", src=relative, dst="一审/函件定稿.txt", version=disk._version(original.stat()))
        target = self.root / item["dst"]
        workflow = CaseWorkflowService(self.db, None, None)
        _, ref = workflow.source(self.root, relative)
        _, manual = workflow.manual_case_source(self.root, relative)
        with self.db() as c:
            c.execute("CREATE TABLE case_archive_materials(case_id,relative_path,review_state)")
            c.execute("INSERT INTO case_archive_materials VALUES(1,?,'confirmed')", (relative,))
            c.execute("CREATE TABLE case_manager_matter_local_links(path,name)")
            c.execute("INSERT INTO case_manager_matter_local_links VALUES(?,?)", (str(original), original.name))
            c.execute("CREATE TABLE case_manager_court_online_attachments(staging_path)")
            c.execute("INSERT INTO case_manager_court_online_attachments VALUES(?)", (str(original),))
            c.execute(
                """INSERT INTO case_manager_local_file_index
                (case_id,relative_path,display_name,size_bytes,mtime_ns,parser_version,updated_at)
                VALUES(1,?,?,8,1,'test','')""",
                (relative, original.name),
            )
            c.execute("""INSERT INTO case_manager_local_file_chunks(file_index_id,chunk_index,chunk_text)
                VALUES(1,0,'原文')""")

        def verify(path):
            with self.db() as c:

                def one(sql):
                    return tuple(c.execute(sql).fetchone())

                current = path.relative_to(self.root)
                self.assertEqual(
                    one("SELECT relative_path,absolute_path FROM case_manager_files"), (str(current), str(path))
                )
                self.assertEqual(one("SELECT * FROM case_manager_matter_local_links"), (str(path), path.name))
                self.assertEqual(one("SELECT * FROM case_manager_court_online_attachments"), (str(path),))
                self.assertEqual(
                    one("SELECT relative_path,review_state FROM case_archive_materials"),
                    (current.as_posix(), "confirmed"),
                )
                self.assertEqual(
                    one("""SELECT relative_path,display_name,chunk_text FROM case_manager_local_file_index i
                                  JOIN case_manager_local_file_chunks f ON i.id=f.file_index_id"""),
                    (current.as_posix(), path.name, "原文"),
                )
                self.assertEqual(automation.resolve_moved_case_path(c, str(original), "2020-01-01"), str(path))
            self.assertEqual(workflow.source(self.root, relative, ref["sha256"], "2020-01-01")[0], path)
            self.assertEqual(workflow.reference_source(self.root, manual), path)

        result = disk.execute(*self.args, [item])
        self.assertEqual(result["status"], "complete", result)
        self.assertEqual(disk.execute(*self.args, [item]), result)
        self.assertEqual(disk.recover(*self.args), result)
        self.assertFalse(original.exists())
        verify(target)
        original.write_bytes(b"new")
        self.assertEqual(disk.undo(*self.args)["status"], "partial")
        self.assertEqual(original.read_bytes(), b"new")
        verify(target)
        original.unlink()
        result = disk.undo(*self.args)
        self.assertEqual(result["status"], "undone", result)
        self.assertFalse(target.parent.exists())
        verify(original)
        self.assertEqual(disk.undo(*self.args), result)
        with self.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM case_manager_folder_path_changes").fetchone()[0], 2)

    def test_diagram_review_locates_moved_source_without_trusting_reused_name(self):
        from backend.case_visualization import CaseVisualizationService

        item = self.item()
        diagram = {"updated_at": "2020-01-01T12:00:00Z"}
        refs = [{"id": "x", "path": item["src"]}]
        disk.execute(*self.args, [item])
        (self.root / item["src"]).write_bytes(b"different")
        service = CaseVisualizationService(CaseWorkflowService(self.db, None, None))
        _, paths = service._review_versions(self.root, refs, {"x"}, diagram)
        self.assertEqual(paths, {"x": item["dst"]})
        diagram.update(updated_at="2090-01-01T00:00:00Z", source_times={"x": diagram["updated_at"]})
        _, paths = service._review_versions(self.root, refs, {"x"}, diagram)
        self.assertEqual(paths, {"x": item["dst"]})

    def test_saved_answer_follows_moved_original_even_when_old_name_reused(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from backend.case_files import register_case_file_routes

        app = FastAPI()
        register_case_file_routes(app, self.db, self.root, parse_file=None, call_ai=None)
        item = self.item()
        disk.execute(*self.args, [item])
        (self.root / item["src"]).write_bytes(b"unrelated new file")
        endpoint = "/api/case-manager/cases/1/local-files/citation-location"
        body = dict(path=item["src"], recorded_at_ms=1700000000000)
        with TestClient(app) as client:
            self.assertEqual(client.post(endpoint, json=body).json(), {"current_path": item["dst"]})
            new = client.post(endpoint, json=dict(body, recorded_at_ms=4000000000000))
            self.assertEqual(new.json(), {"current_path": item["src"]})
            path = self.root / item["dst"]
            path.rename(self.root / "side.txt")
            path.write_bytes(b"different file")
            self.assertEqual(client.post(endpoint, json=body).status_code, 409)
            self.assertEqual(client.post(endpoint, json=dict(body, path="../other.txt")).status_code, 400)

    def test_evidence_book_uses_the_confirmed_plan_source_after_move_and_name_reuse(self):
        workflow = CaseWorkflowService(self.db, None, None)
        item = self.item("发票.pdf", "证据/发票.pdf", b"original")
        _, plan = workflow.create(1, dict(kind="evidence_plan", paths=[item["src"]], draft="发票金额为十元。"))
        plan["status"] = "completed"
        workflow.save(self.root, plan)
        disk.execute(*self.args, [item])
        (self.root / item["src"]).write_bytes(b"reused")
        entry = dict(title="发票", purpose="用于核对金额", materials=[dict(path=item["src"], pages="1")])
        _, book = workflow.create(
            1,
            dict(
                kind="evidence_book",
                plan_id=plan["id"],
                plan_revision=1,
                paths=[item["src"]],
                entries=[entry],
                confirmed=True,
                gaps_acknowledged=True,
            ),
        )
        self.assertEqual(workflow.input_path(self.root, book, book["sources"][0]).read_bytes(), b"original")
        self.assertEqual(book["source_times"][item["src"]], plan["created_at"])

    def test_copy_is_independent_and_undo_preserves_edits_replacements_and_last_copy(self):
        items = [self.item(f"{i}.txt", f"清单/{i}.txt") for i in range(4)]
        result = disk.execute(*self.args, items, copy_root=self.copy)
        self.assertEqual(result["status"], "complete", result)
        files = [self.copy / item["dst"] for item in items]
        self.assertTrue(all((self.root / item["src"]).exists() for item in items))
        self.assertFalse(files[0].samefile(self.root / items[0]["src"]))
        with self.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM case_manager_folder_path_changes").fetchone()[0], 0)
        old = files[0].stat()
        files[0].write_bytes(b"changed")
        os.utime(files[0], ns=(old.st_atime_ns, old.st_mtime_ns))
        files[1].rename(self.copy / "moved.txt")
        files[1].write_bytes(b"example")
        (self.root / items[2]["src"]).unlink()
        result = disk.undo(*self.args)
        self.assertEqual(result["status"], "partial")
        self.assertEqual([row["status"] for row in result["items"]], ["copied"] * 3 + ["undone"])
        self.assertEqual([file.read_bytes() for file in files[:3]], [b"changed", b"example", b"example"])
        self.assertFalse(files[3].exists())

    def test_mixed_batch_rejects_illegal_names_collisions_and_source_version_changes(self):
        for bad in (
            "../a",
            "/abs",
            "C:bad",
            "file:stream",
            "x\\y",
            "nul.txt",
            "COM1.log",
            "a//b",
            "a/./b",
            "a.",
            "a ",
            "~$temp",
            "a.lnk",
            "bad\x00.txt",
            "字" * 90,
        ):
            self.assertFalse(disk.valid_relative(bad), bad)
        destinations = ["../外部.txt", "一审/É.txt", "一审/e\u0301.txt", "变化.txt", "旧.txt", "安全.txt"]
        items = [self.item(f"文件{i}.txt", dst) for i, dst in enumerate(destinations)]
        (self.root / items[3]["src"]).write_bytes(b"later edit")
        (self.root / "旧.txt").write_bytes(b"other")
        result = disk.execute(*self.args, items)
        self.assertEqual([row["status"] for row in result["items"]], ["failed"] * 5 + ["moved"])
        self.assertFalse((self.home / "外部.txt").exists())
        self.assertEqual((self.root / "旧.txt").read_bytes(), b"other")
        self.assertTrue(all((self.root / item["src"]).exists() for item in items[:-1]))
        self.assertEqual(disk.status(self.db, 2, "batch"), None)
        with self.assertRaises(HTTPException):
            disk.execute(*self.args, [dict(items[0], dst="改过.txt")])

    def test_links_hardlinks_and_database_collisions_fail_without_moving(self):
        items = [self.item(f"{i}.txt", f"{i}/材料.txt") for i in range(4)]
        try:
            os.symlink(self.copy, self.root / "0", target_is_directory=True)
            os.link(self.root / "1.txt", self.copy / "alias")
            (self.root / "2.txt").rename(self.copy / "file")
            os.symlink(self.copy / "file", self.root / "2.txt")
        except OSError as exc:
            self.skipTest(f"links not supported here: {exc}")
        with self.db() as c:
            c.execute("CREATE TABLE case_archive_materials(case_id, relative_path)")
            c.execute("INSERT INTO case_archive_materials VALUES(1,'3/材料.txt')")
        result = disk.execute(*self.args, items)
        self.assertTrue(all(row["status"] == "failed" for row in result["items"]), result)
        self.assertFalse((self.copy / "材料.txt").exists())
        self.assertTrue(all((self.root / item["src"]).exists() for item in items))

    def test_recovery_rechecks_even_ordinary_directories_created_by_the_batch(self):
        items = [self.item(f"{i}.txt", f"批次/{i}.txt") for i in range(2)]
        parent = self.root / "批次"
        progress = []

        def report(done, total):
            progress.append((done, total))

        result = disk.execute(
            *self.args,
            items,
            parents={str(parent): None},
            progress=report,
            should_stop=lambda: progress[-1][0] == 1,
        )
        self.assertEqual(result["status"], "interrupted")
        self.assertEqual(progress, [(0, 2), (1, 2)])
        self.assertEqual(result["items"][0]["output_version"], disk._version((parent / "0.txt").stat()))
        parent.rename(self.root / "另一目录")
        parent.mkdir()
        result = disk.recover(*self.args)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(list(parent.iterdir()), [])
        self.assertEqual((self.root / "1.txt").read_bytes(), b"example")
        self.assertEqual(disk.undo(*self.args)["status"], "partial")
        self.assertTrue(parent.exists())

    def test_cancel_recover_uses_created_parent_directory_identity(self):
        item = self.item()
        destination = self.root / "材料"
        with patch.object(disk._File, "digest", side_effect=disk._Stopped):
            report = disk.execute(*self.args, [item], parents={str(destination): None})
        self.assertEqual(report["status"], "interrupted")
        self.assertEqual(disk.recover(*self.args)["status"], "complete")
        self.assertEqual(disk.undo(*self.args)["status"], "undone")
        self.assertFalse(destination.exists())

    def test_kernel_refuses_racing_destination_without_clobber(self):
        item = self.item()
        rename = disk._rename

        def race(src, dst):
            dst.path.write_bytes(b"racing")
            rename(src, dst)

        with patch.object(disk, "_rename", side_effect=race):
            result = disk.execute(*self.args, [item])
        self.assertEqual(result["status"], "partial")
        self.assertEqual((self.root / item["dst"]).read_bytes(), b"racing")
        self.assertEqual((self.root / item["src"]).read_bytes(), b"example")
        with self.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM case_manager_folder_path_changes").fetchone()[0], 0)

    def test_rebind_and_new_shared_binding_block_recovery_and_copy_redirection(self):
        item = self.item()
        result = disk.execute(*self.args, [item], copy_root=self.copy, should_stop=lambda: True)
        self.assertEqual(result["status"], "interrupted")
        self.copy.rename(self.home / "original")
        self.copy.mkdir()
        with self.assertRaises(HTTPException):
            disk.recover(*self.args)
        self.copy.rmdir()
        (self.home / "original").rename(self.copy)
        nested = self.root / "子案"
        nested.mkdir()
        automation.bind_case_folder(self.db, 2, str(nested), nested, nested.stat())
        with self.assertRaises(HTTPException):
            disk.recover(*self.args)
        automation.bind_case_folder(self.db, 1, str(nested), nested, nested.stat())
        with self.assertRaises(HTTPException):
            disk.undo(*self.args)
        self.assertEqual(list(self.copy.iterdir()), [])

    def test_stop_during_copy_and_undo_pending_do_not_publish_unfinished_files(self):
        item = self.item(content=b"x" * 1500000)
        with patch.object(disk, "_check_digest", side_effect=disk._Stopped):
            result = disk.execute(*self.args, [item], copy_root=self.copy)
        self.assertEqual(result["status"], "interrupted")
        self.assertEqual(list((self.copy / "材料").iterdir()), [])
        self.assertEqual(disk.recover(*self.args)["status"], "complete")
        items = [self.item("2.txt", "3.txt")]
        args = self.db, 1, "pending", self.root
        disk.execute(*args, items, should_stop=lambda: True)
        self.assertEqual(disk.undo(*args)["status"], "undone")
        self.assertEqual(disk.recover(*args)["status"], "undone")
        self.assertFalse((self.root / "3.txt").exists())

    def test_crash_after_atomic_publication_and_during_undo_recovers_once(self):
        rename = disk._rename
        unlink = disk._File.unlink

        def after_rename(src, dst):
            rename(src, dst)
            raise PowerLoss

        def after_unlink(file):
            unlink(file)
            raise PowerLoss

        for copy in (None, self.copy):
            item = self.item()
            args = self.db, 1, "copy" if copy else "move", self.root
            with patch.object(disk, "_rename", after_rename), self.assertRaises(PowerLoss):
                disk.execute(*args, [item], copy_root=copy)
            self.assertEqual(disk.status(*args[:-1])["status"], "interrupted")
            self.assertEqual(disk.recover(*args)["status"], "complete")
            with patch.object(disk, "_rename", after_rename), patch.object(disk._File, "unlink", after_unlink):
                with self.assertRaises(PowerLoss):
                    disk.undo(*args)
            result = disk.recover(*args)
            self.assertEqual(result["status"], "undone", result)
            self.assertEqual(disk.recover(*args), result)
            self.assertEqual((self.root / item["src"]).read_bytes(), b"example")
            self.assertFalse(((copy or self.root) / item["dst"]).exists())
        with self.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM case_manager_folder_path_changes").fetchone()[0], 2)
