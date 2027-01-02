import asyncio
import json
import sqlite3
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from backend.case_automation import (
    CONTRACT_SUBDIR,
    COURT_DOCUMENT_SUBDIR,
    ENTRUST_TYPE_DEFINITIONS,
    _set_court_document_default_tag,
    ensure_court_document_directory,
    _chinese_year_month,
    _contract_profile_fingerprint,
    bind_case_folder,
    analyze_docx,
    build_fee_clause,
    ensure_case_automation_schema,
    fill_contract_docx,
    get_folder_binding,
    register_case_automation_routes,
    resolve_moved_case_path,
    safe_subfolder_name,
    save_case_folder_names,
    series_child_folder_name,
    store_case_file,
    validate_case_folder,
)


class CaseAutomationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.database = self.root / "case-manager.db"

        def get_db():
            connection = sqlite3.connect(self.database)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            return connection

        self.get_db = get_db
        with self.get_db() as connection:
            connection.execute(
                "CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT)"
            )
            connection.execute(
                "INSERT INTO case_manager_cases(id,title) VALUES (1,'测试案件')"
            )
            connection.commit()
        ensure_case_automation_schema(self.get_db)
        self.case_folder = self.root / "具体案件"
        self.case_folder.mkdir()
        stat = self.case_folder.stat()
        bind_case_folder(self.get_db, 1, str(self.case_folder), self.case_folder.resolve(), stat)

    def tearDown(self):
        self.temporary.cleanup()

    def test_folder_defaults_upgrade_only_previous_work_product_name_until_reset(self):
        expected = {"ai_answer": "stella办案工作成果", "mail_material": "#Stella邮箱材料",
                    "court_document": "#Stella短信电子送达", "download_material": "#Stella下载材料",
                    "contract": "#委托合同及授权", "case_archive": "#Stella案卷归档"}
        self.assertEqual(get_folder_binding(self.get_db, 1)["subdirs"], expected)
        legacy = {**expected, "ai_answer": "Stella办案成果", "mail_material": "#邮箱案件材料",
                  "court_document": "#Stella电子送达归档", "download_material": "#下载材料",
                  "case_archive": "Stella案卷归档"}
        old = self.case_folder / legacy["mail_material"]
        old.mkdir()
        (old / "材料.txt").write_text("test")
        with self.get_db() as connection:
            connection.execute("DELETE FROM app_preferences WHERE preference_key='case_folder_names'")
            connection.execute("UPDATE case_manager_folder_bindings SET subdirs_json='{}'")
        self.assertEqual(get_folder_binding(self.get_db, 1)["subdirs"], {**legacy, "ai_answer": expected["ai_answer"]})
        self.assertTrue((old / "材料.txt").exists())
        save_case_folder_names(self.get_db, expected)
        self.assertTrue((self.case_folder / expected["mail_material"] / "材料.txt").exists())

    def test_legacy_path_change_table_is_upgraded_without_losing_records(self):
        with self.get_db() as connection:
            connection.execute("DROP TABLE case_manager_folder_path_changes")
            connection.execute("CREATE TABLE case_manager_folder_path_changes (id INTEGER PRIMARY KEY, old_path TEXT NOT NULL, new_path TEXT NOT NULL)")
            connection.execute("INSERT INTO case_manager_folder_path_changes VALUES (1, '/old', '/new')")
            connection.commit()
        ensure_case_automation_schema(self.get_db)
        ensure_case_automation_schema(self.get_db)
        with self.get_db() as connection:
            row = connection.execute("SELECT * FROM case_manager_folder_path_changes").fetchone()
            self.assertEqual((row['old_path'], row['new_path']), ('/old', '/new'))
            self.assertIsNone(row['root_path'])
            self.assertIsNone(row['completed_at'])
            connection.execute("INSERT INTO case_manager_folder_path_changes (root_path, old_path, new_path, source_inode) VALUES ('/root', '/root/a', '/root/b', '123')")
            self.assertEqual(connection.execute("SELECT count(*) FROM case_manager_folder_path_changes WHERE root_path='/root' AND completed_at IS NULL").fetchone()[0], 1)

    def test_large_filesystem_identifiers_round_trip_and_detect_replacement(self):
        real_stat = self.case_folder.stat()
        original_stat = Path.stat
        large_inode = (1 << 80) + 17
        large_device = (1 << 64) + 9

        class LargeStat:
            st_ino = large_inode
            st_dev = large_device
            def __getattr__(self, name):
                return getattr(real_stat, name)

        def stat_with_large_id(path, *args, **kwargs):
            if path == self.case_folder:
                return LargeStat()
            return original_stat(path, *args, **kwargs)

        with patch.object(Path, "stat", stat_with_large_id):
            bind_case_folder(self.get_db, 1, str(self.case_folder), self.case_folder, LargeStat())
            self.assertTrue(get_folder_binding(self.get_db, 1, required=True)["available"])
            with self.get_db() as connection:
                row = connection.execute("SELECT inode,device_id FROM case_manager_folder_bindings WHERE case_id=1").fetchone()
            self.assertEqual(row["inode"], f"fsid:{large_inode}")
            self.assertEqual(row["device_id"], f"fsid:{large_device}")
            LargeStat.st_ino += 1
            replaced = get_folder_binding(self.get_db, 1)
            self.assertEqual(replaced["status"], "replaced")
            self.assertEqual(replaced["inode"], large_inode)

    def test_subdirectories_are_created_only_when_used_and_never_overwrite(self):
        self.assertFalse((self.case_folder / COURT_DOCUMENT_SUBDIR).exists())
        self.assertFalse((self.case_folder / CONTRACT_SUBDIR).exists())

        first = store_case_file(
            self.get_db, 1, "court_document", "裁定书.pdf", b"%PDF-test"
        )
        second = store_case_file(
            self.get_db, 1, "court_document", "裁定书.pdf", b"%PDF-second"
        )

        self.assertTrue((self.case_folder / COURT_DOCUMENT_SUBDIR).is_dir())
        self.assertFalse((self.case_folder / CONTRACT_SUBDIR).exists())
        self.assertEqual(Path(first["absolute_path"]).name, "裁定书.pdf")
        self.assertEqual(Path(second["absolute_path"]).name, "裁定书_2.pdf")
        self.assertEqual(Path(first["absolute_path"]).read_bytes(), b"%PDF-test")

    def test_folder_names_rename_existing_material_and_apply_to_all_bindings(self):
        with self.get_db() as connection:
            connection.execute("INSERT INTO case_manager_cases VALUES (2,'另一个案件')")
        second = self.root / "另一个案件"
        second.mkdir()
        bind_case_folder(self.get_db, 2, str(second), second.resolve(), second.stat())
        original = store_case_file(self.get_db, 1, "mail_material", "材料.pdf", b"mail")
        court = store_case_file(self.get_db, 2, "court_document", "送达.pdf", b"court")
        old_path = Path(original["absolute_path"])
        with self.get_db() as connection:
            connection.execute("CREATE TABLE case_manager_court_online_attachments(staging_path TEXT)")
            connection.execute("INSERT INTO case_manager_court_online_attachments VALUES (?)", (court["absolute_path"],))
            connection.execute("CREATE TABLE case_archive_materials(case_id INTEGER,relative_path TEXT)")
            connection.execute("INSERT INTO case_archive_materials VALUES (1,?)", (original["relative_path"],))

        result = save_case_folder_names(self.get_db, {"mail_material": "邮件_%收件", "court_document": "送达材料",
                                                       "contract": "本案授权"})
        self.assertEqual(result["renamed_count"], 2)
        self.assertEqual(result["pending_count"], 0)
        self.assertFalse(old_path.exists())
        expected = self.case_folder.resolve() / "邮件_%收件" / "材料.pdf"
        self.assertEqual(expected.read_bytes(), b"mail")
        self.assertFalse((self.case_folder / "本案授权").exists())
        with self.get_db() as connection:
            self.assertEqual(resolve_moved_case_path(connection, str(old_path)), str(expected))
            old_path.parent.mkdir()
            old_path.write_bytes(b"reused name")
            self.assertEqual(resolve_moved_case_path(connection, str(old_path), "2000-01-01T00:00:00+08:00"),
                             str(expected))
            self.assertEqual(resolve_moved_case_path(connection, str(old_path), "2099-01-01T00:00:00+08:00"),
                             str(old_path))
            row = connection.execute("SELECT relative_path,absolute_path FROM case_manager_files WHERE id=?",
                                     (original["id"],)).fetchone()
            self.assertEqual(tuple(row), ("邮件_%收件/材料.pdf", str(expected)))
            path = connection.execute("SELECT staging_path FROM case_manager_court_online_attachments").fetchone()[0]
            self.assertEqual(Path(path).read_bytes(), b"court")
            self.assertEqual(Path(path).parent.name, "送达材料")
            self.assertEqual(connection.execute("SELECT relative_path FROM case_archive_materials").fetchone()[0],
                             "邮件_%收件/材料.pdf")
        authorization = store_case_file(self.get_db, 2, "authorization", "授权.docx", b"authorization")
        self.assertEqual(Path(authorization["absolute_path"]).parent.name, "本案授权")

    def test_folder_name_collision_preserves_sources_and_is_retried(self):
        stored = store_case_file(self.get_db, 1, "mail_material", "资料.pdf", b"stella")
        other = self.case_folder / "新材料"
        other.mkdir()
        (other / "资料.pdf").write_bytes(b"manual")
        result = save_case_folder_names(self.get_db, {"mail_material": "新材料"})
        self.assertEqual(result["pending_count"], 1)
        self.assertEqual(Path(stored["absolute_path"]).read_bytes(), b"stella")
        self.assertEqual((other / "资料.pdf").read_bytes(), b"manual")
        other.rename(self.case_folder / "手工材料")
        self.assertEqual(get_folder_binding(self.get_db, 1)["subdirs"]["mail_material"], "新材料")
        self.assertEqual((other / "资料.pdf").read_bytes(), b"stella")
        self.assertEqual((self.case_folder / "手工材料" / "资料.pdf").read_bytes(), b"manual")

    # Renaming a parent alone is recoverable. An ejected volume also
    # makes the native reference unavailable.
    @patch('backend.case_folder_native.locate', new=lambda locator: None)
    def test_offline_folder_applies_most_recent_names_when_remounted(self):
        volume = self.root / "测试卷"
        case = volume / "测试案"
        case.mkdir(parents=True)
        bind_case_folder(self.get_db, 1, str(case), case.resolve(), case.stat())
        store_case_file(self.get_db, 1, "download_material", "扫描.pdf", b"scan")
        detached = self.root / "离线卷"
        volume.rename(detached)
        result = save_case_folder_names(self.get_db, {"download_material": "本案扫描"})
        self.assertEqual(result["pending_count"], 1)
        self.assertEqual(save_case_folder_names(self.get_db, {"download_material": "收件"})["pending_count"], 1)
        detached.rename(volume)
        self.assertEqual(get_folder_binding(self.get_db, 1)["subdirs"]["download_material"], "收件")
        self.assertEqual((case / "收件" / "扫描.pdf").read_bytes(), b"scan")
        self.assertFalse((case / "本案扫描").exists())

    def test_invalid_or_duplicate_folder_names_are_rejected_before_rename(self):
        original = store_case_file(self.get_db, 1, "mail_material", "材料.pdf", b"mail")
        for names in ({"mail_material": "../其他"}, {"mail_material": "CON"},
                      {"mail_material": "资料", "download_material": "资料"}):
            with self.assertRaises(HTTPException) as error:
                save_case_folder_names(self.get_db, names)
            self.assertEqual(error.exception.status_code, 400)
        self.assertEqual(Path(original["absolute_path"]).read_bytes(), b"mail")

    def test_pending_rename_recovers_paths_after_interrupted_database_commit(self):
        stored = store_case_file(self.get_db, 1, "mail_material", "材料.pdf", b"mail")
        source = Path(stored["absolute_path"]).parent
        target = source.parent / "新邮件目录"
        with self.get_db() as connection:
            names = get_folder_binding(self.get_db, 1)["subdirs"]
            names["mail_material"] = target.name
            connection.execute("UPDATE app_preferences SET value_json=? WHERE preference_key='case_folder_names'", (json.dumps(names),))
            connection.execute(
                "INSERT INTO case_manager_folder_path_changes "
                "(root_path,old_path,new_path,source_inode,applied_names_json) VALUES (?,?,?,?,?)",
                (str(source.parent), str(source), str(target), str(source.stat().st_ino), json.dumps(names)),
            )
        source.rename(target)
        binding = get_folder_binding(self.get_db, 1)
        self.assertEqual(binding["renamed_subdirs"], 1)
        self.assertEqual(binding["subdirs"]["mail_material"], target.name)
        self.assertEqual((target / "材料.pdf").read_bytes(), b"mail")
        with self.get_db() as connection:
            row = connection.execute("SELECT absolute_path FROM case_manager_files WHERE id=?", (stored["id"],)).fetchone()
            self.assertEqual(row[0], str(target / "材料.pdf"))
            self.assertIsNotNone(connection.execute("SELECT completed_at FROM case_manager_folder_path_changes").fetchone()[0])

    def test_legacy_judicial_delivery_folder_is_renamed_and_index_is_updated(self):
        legacy = self.case_folder / "#法院文书"
        legacy.mkdir()
        archived = legacy / "传票.pdf"
        archived.write_bytes(b"%PDF-test")
        with self.get_db() as connection:
            connection.execute(
                """INSERT INTO case_manager_files
                   (case_id,category,relative_path,absolute_path,sha256,size_bytes,created_at)
                   VALUES (1,'court_document',?,?,?,?,?)""",
                ("#法院文书/传票.pdf", str(archived), "digest", 9, "2026-08-21"),
            )
            connection.commit()

        binding = get_folder_binding(self.get_db, 1, required=True)
        target = self.case_folder / COURT_DOCUMENT_SUBDIR

        self.assertFalse(legacy.exists())
        self.assertEqual((target / "传票.pdf").read_bytes(), b"%PDF-test")
        self.assertEqual(binding["subdirs"]["court_document"], COURT_DOCUMENT_SUBDIR)
        with self.get_db() as connection:
            indexed = connection.execute(
                "SELECT relative_path,absolute_path FROM case_manager_files WHERE case_id=1"
            ).fetchone()
        self.assertEqual(indexed["relative_path"], f"{COURT_DOCUMENT_SUBDIR}/传票.pdf")
        self.assertEqual(indexed["absolute_path"], str((target / "传票.pdf").resolve()))

    def test_apex_archive_merges_collisions_and_updates_each_index(self):
        target = self.case_folder / COURT_DOCUMENT_SUBDIR
        target.mkdir()
        (target / "传票.pdf").write_bytes(b"existing")
        for legacy_name in ("#APEX电子送达归档", "#法院文书"):
            legacy = self.case_folder / legacy_name
            legacy.mkdir()
            archived = legacy / "传票.pdf"
            archived.write_bytes(legacy_name.encode())
            with self.get_db() as connection:
                connection.execute(
                    "INSERT INTO case_manager_files "
                    "(case_id,category,relative_path,absolute_path,sha256,size_bytes,created_at) "
                    "VALUES (1,'court_document',?,?,?,?,?)",
                    (f"{legacy_name}/传票.pdf", str(archived), "digest", 9, "2026-10-13"),
                )
        with patch("backend.case_automation._set_court_document_default_tag") as tag:
            get_folder_binding(self.get_db, 1, required=True)
            tag.assert_called_once_with(target.resolve())
        self.assertEqual((target / "传票.pdf").read_bytes(), b"existing")
        with self.get_db() as connection:
            rows = connection.execute("SELECT * FROM case_manager_files ORDER BY id").fetchall()
        for index, row in enumerate(rows, 2):
            self.assertEqual(row["relative_path"], f"{COURT_DOCUMENT_SUBDIR}/传票_{index}.pdf")
            self.assertTrue(Path(row["absolute_path"]).is_file())
        self.assertFalse((self.case_folder / "#APEX电子送达归档").exists())
        self.assertFalse((self.case_folder / "#法院文书").exists())

    def test_archive_creation_tags_only_folder_and_preserves_later_user_edits(self):
        with patch("backend.case_automation._set_court_document_default_tag") as tag:
            first = store_case_file(self.get_db, 1, "court_document", "传票.pdf", b"first")
            store_case_file(self.get_db, 1, "court_document", "传票.pdf", b"second")
            tag.assert_called_once_with((self.case_folder / COURT_DOCUMENT_SUBDIR).resolve())
        self.assertEqual(COURT_DOCUMENT_SUBDIR, "#Stella短信电子送达")
        self.assertEqual(Path(first["absolute_path"]).parent.name, COURT_DOCUMENT_SUBDIR)

    def test_archive_default_tag_is_important_red_and_retains_other_tags(self):
        folder = self.case_folder / COURT_DOCUMENT_SUBDIR
        folder.mkdir()
        with patch("backend.case_automation.sys.platform", "darwin"), \
             patch("backend.case_files._finder_tags_for_path", return_value=[
                 {"name": "待核对", "color_index": 3},
                 {"name": "重要", "color_index": 5},
             ]), \
             patch("backend.case_files._write_finder_tag_values") as write, \
             patch("backend.case_files._set_finder_info_color") as color:
            _set_court_document_default_tag(folder)
        write.assert_called_once_with(folder, ["待核对\n3", "重要\n6"])
        color.assert_called_once_with(folder, 6)

    def test_archive_tag_failure_does_not_block_writes(self):
        with patch("backend.case_automation.sys.platform", "darwin"), \
             patch("backend.case_files._write_finder_tag_values", side_effect=OSError("unsupported")):
            result = store_case_file(self.get_db, 1, "court_document", "传票.pdf", b"safe")
        self.assertEqual(Path(result["absolute_path"]).read_bytes(), b"safe")

    def test_archive_directory_never_follows_symlink(self):
        outside = self.root / "outside"
        outside.mkdir()
        (self.case_folder / COURT_DOCUMENT_SUBDIR).symlink_to(outside, target_is_directory=True)
        with self.assertRaises(HTTPException):
            ensure_court_document_directory(self.case_folder)
        self.assertEqual(list(outside.iterdir()), [])

    def test_broad_directories_are_rejected(self):
        for path in ("/", str(Path.home())):
            with self.assertRaises(HTTPException):
                validate_case_folder(path)

    def test_binding_survives_device_id_change_and_repairs_stored_identity(self):
        current = self.case_folder.stat()
        with self.get_db() as connection:
            connection.execute(
                "UPDATE case_manager_folder_bindings SET device_id=? WHERE case_id=1",
                (int(current.st_dev) + 1,),
            )
            connection.commit()

        binding = get_folder_binding(self.get_db, 1, required=True)

        self.assertTrue(binding["available"])
        self.assertEqual(binding["status"], "active")
        self.assertEqual(binding["device_id"], current.st_dev)
        with self.get_db() as connection:
            stored = connection.execute(
                "SELECT device_id FROM case_manager_folder_bindings WHERE case_id=1"
            ).fetchone()
        self.assertEqual(stored["device_id"], current.st_dev)

    def test_binding_still_rejects_a_replaced_directory(self):
        original = self.root / "原目录"
        self.case_folder.rename(original)
        self.case_folder.mkdir()

        binding = get_folder_binding(self.get_db, 1)

        self.assertFalse(binding["available"])
        self.assertEqual(binding["status"], "replaced")
        with self.assertRaises(HTTPException):
            get_folder_binding(self.get_db, 1, required=True)

    def _seed_series_cases(self):
        with self.get_db() as connection:
            connection.execute("ALTER TABLE case_manager_cases ADD COLUMN case_kind TEXT")
            connection.execute("ALTER TABLE case_manager_cases ADD COLUMN parent_series_id INTEGER")
            connection.execute(
                "UPDATE case_manager_cases SET case_kind='series', title='测试系列案' WHERE id=1"
            )
            connection.execute(
                """INSERT INTO case_manager_cases(id,title,case_kind,parent_series_id)
                   VALUES (2,'测试系列案·范国华案','series_child',1)"""
            )
            connection.execute(
                """INSERT INTO case_manager_cases(id,title,case_kind,parent_series_id)
                   VALUES (3,'测试系列案·林远合案','series_child',1)"""
            )
            connection.execute(
                """INSERT INTO case_manager_cases(id,title,case_kind,parent_series_id)
                   VALUES (4,'未绑定系列案','series',NULL)"""
            )
            connection.execute(
                """INSERT INTO case_manager_cases(id,title,case_kind,parent_series_id)
                   VALUES (5,'未绑定系列案·赵太宇案','series_child',4)"""
            )
            connection.commit()

    @staticmethod
    def _route_app():
        class RouteApp:
            def __init__(self):
                self.routes = {}

            def _decorator(self, method, path):
                def register(fn):
                    self.routes[(method, path)] = fn
                    return fn
                return register

            def on_event(self, event): return lambda fn: fn
            def get(self, path): return self._decorator("GET", path)
            def put(self, path): return self._decorator("PUT", path)
            def post(self, path): return self._decorator("POST", path)
            def delete(self, path): return self._decorator("DELETE", path)

        return RouteApp()

    @staticmethod
    def _json_request(payload):
        class JsonRequest:
            async def json(self):
                return payload

        return JsonRequest()

    def test_open_case_folder_uses_current_binding_and_blocks_unbound_cases(self):
        app = self._route_app()
        register_case_automation_routes(app, self.get_db)
        open_folder = app.routes[("POST", "/api/case-manager/cases/{case_id}/folder-binding/open")]
        with patch("backend.case_automation.has_opener", return_value=True), \
                patch("backend.case_automation.run_desktop") as launch:
            self.assertEqual(open_folder(1), {"ok": True})
            with self.assertRaises(HTTPException) as caught:
                open_folder(999)
            self.assertEqual(caught.exception.status_code, 409)
            launch.assert_called_once_with(["open", str(self.case_folder.resolve())], check=True)

    def test_open_case_folder_reports_shared_folder_error_without_path(self):
        app = self._route_app()
        register_case_automation_routes(app, self.get_db)
        open_folder = app.routes[("POST", "/api/case-manager/cases/{case_id}/folder-binding/open")]
        binding = {"real_path": r"\\?\UNC\mac\Home\private-case"}
        for error, status, hint in ((FileNotFoundError("private-case"), 409, "共享文件夹"),
                                    (PermissionError("private-case"), 403, "访问权限")):
            with self.subTest(status=status), patch("backend.case_automation.has_opener", return_value=True), \
                    patch("backend.case_automation.get_folder_binding", return_value=binding) as lookup, \
                    patch("backend.case_automation.run_desktop", side_effect=error):
                with self.assertRaises(HTTPException) as caught:
                    open_folder(1)
                lookup.assert_called_once_with(self.get_db, 1, required=True)
                self.assertEqual(caught.exception.status_code, status)
                self.assertIn(hint, caught.exception.detail)
                self.assertNotIn("private-case", caught.exception.detail)

    def test_series_child_folder_is_created_and_bound_inside_series_folder(self):
        self._seed_series_cases()
        app = self._route_app()
        register_case_automation_routes(app, self.get_db)

        result = asyncio.run(
            app.routes[("POST", "/api/case-manager/cases/{case_id}/folder-binding/create-in-series")](
                2, self._json_request({})
            )
        )

        expected = self.case_folder / "范国华案"
        self.assertTrue(expected.is_dir())
        self.assertEqual(Path(result["real_path"]).resolve(), expected.resolve())
        binding = get_folder_binding(self.get_db, 2)
        self.assertTrue(binding["bound"])
        self.assertTrue(binding["available"])
        stored = store_case_file(self.get_db, 2, "court_document", "送达回证.pdf", b"%PDF-test")
        self.assertEqual(
            Path(stored["absolute_path"]).resolve().parent,
            expected.resolve() / COURT_DOCUMENT_SUBDIR,
        )

    def test_series_child_folder_name_conflict_gets_a_suffix(self):
        self._seed_series_cases()
        (self.case_folder / "范国华案").mkdir()
        app = self._route_app()
        register_case_automation_routes(app, self.get_db)

        result = asyncio.run(
            app.routes[("POST", "/api/case-manager/cases/{case_id}/folder-binding/create-in-series")](
                2, self._json_request({})
            )
        )

        self.assertTrue((self.case_folder / "范国华案_2").is_dir())
        self.assertEqual(Path(result["real_path"]).name, "范国华案_2")

    def test_series_child_folder_accepts_sanitized_custom_name(self):
        self._seed_series_cases()
        app = self._route_app()
        register_case_automation_routes(app, self.get_db)

        result = asyncio.run(
            app.routes[("POST", "/api/case-manager/cases/{case_id}/folder-binding/create-in-series")](
                3, self._json_request({"name": "林远合/二审:庭"})
            )
        )

        expected = self.case_folder / "林远合_二审_庭"
        self.assertTrue(expected.is_dir())
        self.assertEqual(Path(result["real_path"]).name, "林远合_二审_庭")

    def test_series_child_folder_rejects_non_series_child_and_unbound_series(self):
        self._seed_series_cases()
        app = self._route_app()
        register_case_automation_routes(app, self.get_db)
        create = app.routes[("POST", "/api/case-manager/cases/{case_id}/folder-binding/create-in-series")]

        with self.assertRaises(HTTPException) as not_child:
            asyncio.run(create(1, self._json_request({})))
        self.assertEqual(not_child.exception.status_code, 400)

        with self.assertRaises(HTTPException) as unbound:
            asyncio.run(create(5, self._json_request({})))
        self.assertEqual(unbound.exception.status_code, 409)
        self.assertIn("系列案件", unbound.exception.detail)

    def test_series_child_folder_name_helpers(self):
        self.assertEqual(series_child_folder_name("保利系列案", "保利系列案·范国华案"), "范国华案")
        self.assertEqual(series_child_folder_name("保利系列案", "自定义子案"), "自定义子案")
        self.assertEqual(safe_subfolder_name('a/b<c>:d"e|f?g*h'), "a_b_c__d_e_f_g_h")
        self.assertEqual(safe_subfolder_name(" .. "), "")

    def test_series_child_binds_existing_folder_inside_series_folder(self):
        self._seed_series_cases()
        existing = self.case_folder / "现有子文件夹"
        existing.mkdir()
        app = self._route_app()
        register_case_automation_routes(app, self.get_db)
        bind = app.routes[("POST", "/api/case-manager/cases/{case_id}/folder-binding/bind-in-series")]

        result = asyncio.run(bind(2, self._json_request({"name": "现有子文件夹"})))

        self.assertEqual(Path(result["real_path"]).resolve(), existing.resolve())
        binding = get_folder_binding(self.get_db, 2)
        self.assertTrue(binding["bound"])
        self.assertTrue(binding["available"])

        with self.assertRaises(HTTPException) as missing:
            asyncio.run(bind(3, self._json_request({"name": "不存在"})))
        self.assertEqual(missing.exception.status_code, 404)

    def test_series_folder_options_list_existing_folders(self):
        self._seed_series_cases()
        (self.case_folder / "范国华案旧档").mkdir()
        (self.case_folder / COURT_DOCUMENT_SUBDIR).mkdir()
        (self.case_folder / CONTRACT_SUBDIR).mkdir()
        (self.case_folder / ".隐藏目录").mkdir()
        (self.case_folder / "普通文件.txt").write_bytes(b"text")
        app = self._route_app()
        register_case_automation_routes(app, self.get_db)
        options = app.routes[("GET", "/api/case-manager/cases/{case_id}/folder-binding/series-options")]

        bound = options(2)
        self.assertTrue(bound["bound"])
        self.assertEqual([item["name"] for item in bound["folders"]], ["范国华案旧档"])

        unbound = options(5)
        self.assertFalse(unbound["bound"])
        self.assertEqual(unbound["folders"], [])


    def test_split_run_placeholder_and_table_placeholder_are_filled(self):
        from docx import Document

        template = self.root / "template.docx"
        document = Document()
        paragraph = document.add_paragraph()
        paragraph.add_run("案件：{{案件")
        paragraph.add_run("名称}}")
        cell = document.add_table(rows=1, cols=1).cell(0, 0)
        cell.text = "委托人：{{委托人}}"
        document.save(template)

        _, mappings, warnings = analyze_docx(template)
        self.assertFalse(warnings)
        for mapping in mappings:
            mapping["confirmed"] = True
        content, missing = fill_contract_docx(
            template,
            mappings,
            {"case.title": "示丆某诉示一某案", "client.name": "示丆某"},
        )
        output = self.root / "filled.docx"
        output.write_bytes(content)
        rendered = Document(output)
        self.assertIn("示丆某诉示一某案", rendered.paragraphs[0].text)
        self.assertIn("示丆某", rendered.tables[0].cell(0, 0).text)
        self.assertEqual(missing, [])

    def test_unselected_checkbox_does_not_loop_during_contract_fill(self):
        from docx import Document

        template = self.root / "checkbox-template.docx"
        document = Document()
        document.add_paragraph("☐ 代为承认、放弃、变更诉讼请求")
        document.save(template)

        content, missing = fill_contract_docx(
            template,
            [],
            {
                "engagement.authorization_ids": "",
                "engagement.fee_clause": "",
            },
        )
        output = self.root / "checkbox-filled.docx"
        output.write_bytes(content)
        rendered = Document(output)
        self.assertEqual(rendered.paragraphs[0].text, "☐ 代为承认、放弃、变更诉讼请求")
        self.assertEqual(missing, [])

    def test_fee_presets_generate_selected_calculation_method(self):
        recovery = build_fee_clause(
            {
                "fee_plan": "base_risk",
                "fee_config": {
                    "base_amount": "30000",
                    "risk_method": "recovery_rate",
                    "rate": "15",
                    "payment_terms": "签约后三日内支付基础费",
                },
            }
        )
        reduction = build_fee_clause(
            {
                "fee_plan": "pure_risk",
                "fee_config": {"risk_method": "reduction_rate", "rate": "20"},
            }
        )
        self.assertIn("基础律师服务费为30000元", recovery)
        self.assertIn("实际收回的款项", recovery)
        self.assertIn("15%", recovery)
        self.assertIn("不预先收取基础律师服务费", reduction)
        self.assertIn("最终承担金额之差额", reduction)

    def test_known_template_fee_section_and_authorizations_are_applied(self):
        from docx import Document

        template = self.root / "known-template.docx"
        document = Document()
        document.add_paragraph("□调查取证；")
        document.add_paragraph("□提起诉讼；")
        document.add_paragraph("□申请执行；")
        document.add_paragraph("（一）收费方案")
        document.add_paragraph("方案A. 固定收费人民币【】元（大写【】元整）")
        document.add_paragraph("方案B. 分阶段固定收费")
        document.add_paragraph("一审代理费人民币【】元（大写人民币【】万元整）")
        document.add_paragraph("二审代理费人民币【】元（大写人民币【】万元整）")
        document.add_paragraph("方案C. 基础+风险收费")
        document.add_paragraph("基础代理费人民币【】元（大写人民币【】万元整）")
        document.add_paragraph("2.风险代理费")
        document.add_paragraph("差额部分的【】%作为风险代理费")
        document.add_paragraph("无需付款时支付【】万元")
        document.add_paragraph("方案D. 分段回款风险收费")
        document.add_paragraph("（二）收款账号")
        document.save(template)

        content, _ = fill_contract_docx(
            template,
            [],
            {
                "engagement.authorization_ids": "investigate,enforce",
                "engagement.fee_plan": "fixed",
                "engagement.fee_config_json": json.dumps({"base_amount": "30000"}),
            },
        )
        output = self.root / "known-filled.docx"
        output.write_bytes(content)
        paragraphs = [item.text for item in Document(output).paragraphs]
        self.assertIn("☑调查取证；", paragraphs)
        self.assertIn("☐提起诉讼；", paragraphs)
        self.assertIn("☑申请执行；", paragraphs)
        self.assertIn("固定收费人民币30000元（大写叁万元整）", paragraphs)
        self.assertFalse(
            any("方案B" in text or "方案C" in text or "方案D" in text for text in paragraphs)
        )

    def test_contract_authority_text_exactly_matches_editor_selection(self):
        from docx import Document

        template = self.root / "authority-lines-template.docx"
        document = Document()
        document.add_paragraph("第二条 委托代理权限（划√为确认，划×为否认）")
        document.add_paragraph("特别授权，包括（选择项以划√为准）：")
        document.add_paragraph("□调查取证；")
        document.add_paragraph("□提起诉讼；")
        document.add_paragraph("□应诉答辩；")
        document.add_paragraph("第三条 乙方的义务")
        document.save(template)

        selected = [
            "代为申请强制执行、参与执行程序、代为协助法院执行；",
            "代为领取案款；",
            "代为签收相关法律文件；",
        ]
        content, _ = fill_contract_docx(
            template,
            [],
            {
                "engagement.authority_lines": "\n".join(selected),
                "engagement.authorization_ids": "investigate",
                "engagement.fee_clause": "",
            },
        )
        output = self.root / "authority-lines-filled.docx"
        output.write_bytes(content)
        paragraphs = [item.text for item in Document(output).paragraphs]
        self.assertEqual(
            paragraphs[2:5],
            [f"☑{line}" for line in selected],
        )
        self.assertNotIn("□提起诉讼；", paragraphs)

    def test_contract_matter_and_signature_party_follow_current_case(self):
        from docx import Document

        template = self.root / "matter-template.docx"
        document = Document()
        document.add_paragraph(
            "乙方接受甲方委托，委派律师在下列□事项□案件中担任甲方的委托代理人："
        )
        document.add_paragraph("甲方：旧案件委托人        乙方：示例律师事务所（虚构）")
        document.save(template)

        content, _ = fill_contract_docx(
            template,
            [],
            {
                "client.name": "当前案件委托人",
                "engagement.scope": "担任再审审查程序申请人的委托代理人",
                "engagement.matter_kind": "matter",
                "engagement.authorization_ids": "",
                "engagement.fee_clause": "",
            },
        )
        output = self.root / "matter-filled.docx"
        output.write_bytes(content)
        paragraphs = [item.text for item in Document(output).paragraphs]
        self.assertEqual(
            paragraphs[0],
            "乙方接受甲方委托，委派律师在下列事项中担任甲方的委托代理人：",
        )
        self.assertIn("甲方：当前案件委托人", paragraphs[1])
        self.assertNotIn("旧案件委托人", paragraphs[1])

    def test_contract_number_year_and_cover_month_follow_generation_date(self):
        from docx import Document

        template = self.root / "date-template.docx"
        document = Document()
        document.add_paragraph("（2025）粤明思律民字第        号")
        document.add_paragraph("二〇二五年一月")
        document.save(template)

        today = date.today()
        content, _ = fill_contract_docx(
            template,
            [],
            {
                "contract.current_year": str(today.year),
                "contract.cover_month": _chinese_year_month(today),
                "engagement.authorization_ids": "",
                "engagement.fee_clause": "",
            },
        )
        output = self.root / "date-filled.docx"
        output.write_bytes(content)
        paragraphs = [item.text for item in Document(output).paragraphs]
        self.assertEqual(
            paragraphs[0],
            f"（{today.year}）粤明思律民字第        号",
        )
        self.assertEqual(paragraphs[1], _chinese_year_month(today))

    def test_dynamic_stage_and_single_risk_tier_remove_template_markers(self):
        from docx import Document

        template = self.root / "fee-options.docx"
        document = Document()
        for text in (
            "（一）收费方案",
            "方案A.固定收费人民币【】元（大写【】元整）",
            "方案B.分阶段固定收费",
            "一审代理费人民币【】元",
            "二审代理费人民币【】元",
            "方案C.基础风险收费",
            "基础代理费人民币【】元",
            "风险代理费",
            "差额部分【】%",
            "无需付款支付【】万元",
            "方案D.分段回款风险收费",
            "基础代理费人民币【】元",
            "全额回款达到【】万元支付【】万元，未达到【】万元",
            "第1档【】万元以下按【】%",
            "第2档【】至【】万元按【】%",
            "第3档【】至【】万元按【】%",
            "第4档【】万元以上按【】%",
            "（二）收款账号",
        ):
            document.add_paragraph(text)
        document.save(template)

        staged, _ = fill_contract_docx(
            template, [], {
                "engagement.authorization_ids": "",
                "engagement.fee_plan": "staged_fixed",
                "engagement.fee_config_json": json.dumps({
                    "stage_fees": [
                        {"stage": "再审审查", "amount": "40000"},
                        {"stage": "强制执行", "amount": "20000"},
                    ]
                }, ensure_ascii=False),
            }
        )
        staged_path = self.root / "staged.docx"
        staged_path.write_bytes(staged)
        staged_text = "\n".join(p.text for p in Document(staged_path).paragraphs)
        self.assertIn("再审审查代理费", staged_text)
        self.assertIn("强制执行代理费", staged_text)
        self.assertNotIn("一审代理费", staged_text)
        self.assertNotRegex(staged_text, r"方案[ABCD]|【|】")

        tiered, _ = fill_contract_docx(
            template, [], {
                "engagement.authorization_ids": "",
                "engagement.fee_plan": "recovery_tiered",
                "engagement.fee_config_json": json.dumps({
                    "base_amount": "10000",
                    "tiers": [{"lower": "", "upper": "", "rate": "12"}],
                }, ensure_ascii=False),
            }
        )
        tiered_path = self.root / "tiered.docx"
        tiered_path.write_bytes(tiered)
        tiered_text = "\n".join(p.text for p in Document(tiered_path).paragraphs)
        self.assertIn("全部回款金额，按 12% 计收风险代理费", tiered_text)
        self.assertNotIn("全额回款达到", tiered_text)
        self.assertNotRegex(tiered_text, r"方案[ABCD]|【|】")

    def test_footer_uses_dynamic_total_pages_field(self):
        from docx import Document

        template = self.root / "footer.docx"
        document = Document()
        document.add_paragraph("正文")
        document.sections[0].footer.paragraphs[0].text = "第 1 页 共 11 页"
        document.save(template)
        content, _ = fill_contract_docx(
            template, [], {
                "engagement.authorization_ids": "",
                "engagement.fee_clause": "",
            }
        )
        output = self.root / "footer-filled.docx"
        output.write_bytes(content)
        with zipfile.ZipFile(output) as archive:
            footer = archive.read("word/footer1.xml").decode("utf-8")
            settings = archive.read("word/settings.xml").decode("utf-8")
        self.assertIn("NUMPAGES", footer)
        self.assertNotIn("共 11 页", footer)
        self.assertIn("updateFields", settings)

    def test_contract_entrust_types_share_authorization_generator_wording(self):
        arbitration = next(
            item for item in ENTRUST_TYPE_DEFINITIONS if item["id"] == "arbApplicant"
        )
        execution = next(
            item for item in ENTRUST_TYPE_DEFINITIONS if item["id"] == "execApplicant"
        )
        self.assertEqual(arbitration["stage"], "仲裁")
        self.assertEqual(
            arbitration["matter"],
            "在本案仲裁程序中担任申请人的委托代理人",
        )
        self.assertIn("代为选择仲裁员；", arbitration["authority_lines"])
        self.assertIn("代为领取案款；", execution["authority_lines"])

    def test_preview_fingerprint_rejects_changed_form_but_ignores_timestamps(self):
        profile = {
            "template_id": 2,
            "lawyers": [{"name": "示丁某"}],
            "representation_stage": "再审审查",
            "fee_config": {"base_amount": "50000"},
            "updated_at": "2026-07-28 23:00:00",
        }
        first = _contract_profile_fingerprint(74, 2, profile)
        profile["updated_at"] = "2026-07-28 23:10:00"
        self.assertEqual(first, _contract_profile_fingerprint(74, 2, profile))
        profile["fee_config"]["base_amount"] = "60000"
        self.assertNotEqual(first, _contract_profile_fingerprint(74, 2, profile))


if __name__ == "__main__":
    unittest.main()
