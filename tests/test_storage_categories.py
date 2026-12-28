"""Exercise inventory and read-only metadata using a disposable Stella profile."""

import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend.knowledge_search import CorpusIndex
from backend.storage_cleanup import execute_storage_cleanup
from backend.storage_inventory import StorageInventory


class StorageCategoriesTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.home / "Library/Application Support/Stella/PersonalRuntime"
        self.data = self.root / "data"
        self.database = self.root / "legal_kb.db"
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.dict(os.environ, {
            "LEGAL_KB_BACKUP_DIR": str(self.home / "scheduled"),
            "LEGAL_KB_CONFIG_DIR": str(self.root),
            "LEGAL_KB_DATA_DIR": str(self.data),
            "STELLA_SEARCH_CACHE_DIR": str(self.home / "search"),
            "STELLA_CASE_EMBEDDING_DIR": str(self.home / "encoder"),
            "STELLA_KNOWLEDGE_RERANKER_DIR": str(self.home / "ranker"),
        }))

    def inventory(self):
        return StorageInventory(self.root, self.database, self.root / "uploads", self.root / "article_images")

    def write(self, name, size=5):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        return path

    def test_business_records_separate_system_files_from_reviewable_files(self):
        files = {
            "data/backups/before-hearing-case-numbers-20260102-123456-12345678.sqlite3": "maintenance_backups",
            "data/judicial_downloads/notice.pdf": "judicial_downloads",
            "data/judicial_downloads/browser-profile/Default/Cache/data": "judicial_profile",
            "data/judicial_downloads/browser-profile/Default/LOG.log": "judicial_profile",
            "data/contract_previews/example.docx": "contract_previews",
            "data/contract_templates/template.docx": "document_templates",
            "data/pleading-versions/working.json": "document_templates",
            "data/workbuddy-connector/results.sqlite3": "agent_data",
            "data/codex-connector/activity.sqlite3": "agent_data",
            ".phone-sync/phone-key.pem": "phone_sync",
            "legal_kb_public_case_cache.db": "public_case_cache",
            "maintenance/review/example.log": "maintenance_records",
            "legacy/local_ai_secrets.cpython-312.pyc": "project_config",
            "launch_private.py": "project_scripts",
            "data/download-center/copy/file.pdf": "download_records",
        }
        for name in files:
            self.write(name)
        inv = self.inventory()
        actual = {inv.display_path(p): group for p, _, group in inv.iter_classified_files()}
        self.assertEqual(actual, files)
        self.assertFalse(inv.history_backup_candidates(self.root))
        report = inv.get_storage_info(compact=True)
        self.assertEqual(report["total"], report["listed_total"])
        self.assertEqual(report["total"], len(files) * 5)
        manual = {"judicial_downloads", "contract_previews", "download_records", "maintenance_records", "maintenance_backups"}
        for row in report["items"]:
            self.assertEqual(row["kind"], "optional" if row["raw"] in manual else "system")
            self.assertEqual(row.get("manual_files", False), row["raw"] in manual)
        self.assertTrue(all("files" not in item for item in report["items"]))
        items = {item["raw"]: item for item in report["items"]}
        self.assertEqual(items["agent_data"]["breakdown"], [
            {"name": "Codex", "size": 5, "count": 1}, {"name": "WorkBuddy", "size": 5, "count": 1}
        ])
        self.assertNotIn("phone-key.pem", json.dumps(report))

    def test_compact_report_retains_selected_cleanup_and_largest_sources(self):
        for name, size in [("a.docx", 10), ("b.docx", 5), ("c.pdf", 14), ("d.zip", 11), ("e.xls", 7)]:
            self.write("data/download-center/" + name, size)
        self.write("data/dossier-ui-review/completed-1440-light.png")
        self.write(".tmp/unknown.txt")
        inv = self.inventory()
        full = {row["raw"]: row for row in inv.get_storage_info()["items"]}
        compact = {row["raw"]: row for row in inv.get_storage_info(compact=True)["items"]}
        self.assertEqual(len(full["download_records"]["files"]), 5)
        self.assertNotIn("files", compact["download_records"])
        self.assertEqual(compact["review_artifacts"]["files"], full["review_artifacts"]["files"])
        self.assertEqual(compact["temp_files"]["temporary_items"], full["temp_files"]["temporary_items"])
        self.assertEqual([(row["size"], row["count"]) for row in compact["download_records"]["breakdown"]],
                         [(15, 2), (14, 1), (11, 1)])

    def test_search_sources_are_limited_to_this_database_and_known_model_files(self):
        index = CorpusIndex(self.database).path
        self.write(index)
        self.write(index.with_name(index.name + "-wal"))
        self.write(index.with_name("a-different-database.sqlite3"))
        self.write(self.home / "encoder/model_quantized.onnx")
        self.write(self.home / "encoder/vocab.txt")
        self.write(self.home / "encoder/unrelated.bin")
        self.write(self.home / "ranker/model_quantized.onnx")
        self.write(self.home / "ranker/tokenizer.json")
        self.write(self.home / "ranker/python/tokenizers/engine.so")
        self.write(self.home / "ranker/unrelated.pdf")
        inv = self.inventory()
        result = inv.get_storage_info()
        self.assertEqual(result["total"], 35)
        self.assertEqual({row["raw"]: row["count"] for row in result["items"]},
                         {"search_index": 1, "database_sidecars": 1, "search_models": 4, "search_dependencies": 1})
        for row in result["items"]:
            expected = "rebuildable" if row["raw"] in {"search_models", "search_index"} else "system"
            self.assertEqual(row["kind"], expected)
        names = {inv.display_path(p) for p, _, key in inv.iter_classified_files() if key == "search_models"}
        self.assertEqual(len(names), 4)
        self.assertIn("向量检索模型/model_quantized.onnx", names)
        self.assertIn("相关性排序模型/model_quantized.onnx", names)
        self.assertFalse(any(str(self.home) in name for name in names))

    def test_originals_changed_since_preview_abort_the_whole_selection(self):
        first = self.write("uploads/first.docx")
        second = self.write("uploads/second.docx")
        with closing(sqlite3.connect(self.database)) as conn:
            conn.execute("CREATE TABLE articles(id INTEGER, title TEXT, source_localpath TEXT, source_filename TEXT)")

        inv = self.inventory()
        def get_db():
            return sqlite3.connect(self.database)

        def delete(kind, revisions):
            body = {"type": kind, "revisions": revisions}
            if kind == "files":
                body["paths"] = list(revisions)
            return asyncio.run(execute_storage_cleanup(body, inv, get_db=get_db, runtime_state=None))

        revisions = {f["path"]: f["revision"] for f in inv.get_upload_files(get_db)["files"]}
        added = self.write("uploads/new.pdf")
        self.assertFalse(delete("uploads", revisions)["ok"])
        self.assertTrue(added.exists())
        second.write_bytes(b"changed")
        self.assertFalse(delete("files", revisions)["ok"])
        self.assertTrue(first.exists() and second.exists())
        self.assertTrue(delete("files", {str(first): revisions[str(first)]})["ok"])
        self.assertFalse(first.exists())
        self.assertTrue(second.exists() and added.exists())

    def test_upload_cleanup_excludes_other_features_originals(self):
        protected = {
            "邮箱发票/invoice.pdf": "mail_attachments",
            "企业邮箱发票/file.xml": "mail_attachments",
            "网易企业邮箱发票/receipt.pdf": "mail_attachments",
            "邮箱附件/sample/2026-12/attachment.docx": "mail_attachments",
            "recordings/audio.wav": "recording_files",
            "case-entry-resources/upload": "case_entry_resources",
            "filing_lawyer_certificates/certificate.pdf": "filing_materials",
            "automated_filing_complaint_uploads/complaint.pdf": "filing_materials",
            "article-images/image.png": "article_images",
            "article-workbooks/revision.xlsx": "article_workbooks",
        }
        root = self.root / "uploads"
        article = self.write(root / "invoice.pdf")
        for name in protected:
            self.write(root / name)
        with closing(sqlite3.connect(self.database)) as conn:
            conn.execute("CREATE TABLE articles(id INTEGER, title TEXT, source_localpath TEXT, source_filename TEXT)")
            conn.execute("INSERT INTO articles VALUES(1, 'fixture', NULL, '邮箱发票/invoice.pdf')")
            conn.execute("INSERT INTO articles VALUES(2, 'legacy', NULL, 'invoice.pdf')")
            conn.commit()

        def get_db():
            connection = sqlite3.connect(self.database)
            connection.row_factory = sqlite3.Row
            return connection

        inv = self.inventory()
        listing = inv.get_upload_files(get_db)["files"]
        self.assertEqual([row["name"] for row in listing], [article.name])
        self.assertTrue(listing[0]["association_ambiguous"])
        for name, key in protected.items():
            path = root / name
            self.assertEqual(inv.category_for_path(path, self.root), key)
            result = asyncio.run(execute_storage_cleanup(
                {"type": "files", "paths": [str(article), str(path)]}, inv, get_db=get_db, runtime_state=None))
            self.assertFalse(result["ok"])
            self.assertTrue(article.exists())
        result = asyncio.run(execute_storage_cleanup({"type": "uploads"}, inv, get_db=get_db, runtime_state=None))
        self.assertTrue(result["ok"])
        self.assertFalse(article.exists())
        self.assertEqual(result["count"], 1)
        self.assertTrue(all((root / name).is_file() for name in protected))
        with closing(get_db()) as conn:
            self.assertEqual([row[0] for row in conn.execute("SELECT source_filename FROM articles ORDER BY id")],
                             ["邮箱发票/invoice.pdf", "invoice.pdf"])

    def test_rollback_batch_rechecks_each_snapshot_before_removal(self):
        first = self.write("data/history_backups/first.db")
        second = self.write("data/history_backups/second.db")
        inv = self.inventory()
        files = inv.get_history_backup_files(check_integrity=False)["files"]
        body = {"type": "history_backup_files", "paths": [str(first), str(second)],
                "revisions": {f["path"]: f["revision"] for f in files}}
        unlink = Path.unlink

        def replace_next(path):
            unlink(path)
            if path == first:
                second.write_bytes(b"new snapshot")

        with patch.object(Path, "unlink", replace_next):
            result = asyncio.run(execute_storage_cleanup(body, inv, get_db=None, runtime_state=None))
        self.assertFalse(result["ok"])
        self.assertEqual((result["count"], result["bytes"]), (1, 5))
        self.assertFalse(first.exists())
        self.assertEqual(second.read_bytes(), b"new snapshot")

    def test_backup_directory_inside_uploads_is_not_an_article_original(self):
        article = self.write("uploads/document.pdf")
        folder = self.root / "uploads/scheduled"
        backup = self.write(folder / "databases/legal_kb-20261210-032000.db")
        settings = self.write(folder / "backup-settings.json")
        with closing(sqlite3.connect(self.database)) as conn:
            conn.execute("CREATE TABLE articles(id INTEGER, title TEXT, source_localpath TEXT, source_filename TEXT)")

        def get_db():
            return sqlite3.connect(self.database)

        with patch.dict(os.environ, {"LEGAL_KB_BACKUP_DIR": str(folder)}):
            inv = self.inventory()
            self.assertEqual([item["name"] for item in inv.get_upload_files(get_db)["files"]], [article.name])
            selected = asyncio.run(execute_storage_cleanup(
                {"type": "files", "paths": [str(article), str(backup)]}, inv, get_db=get_db, runtime_state=None))
            self.assertFalse(selected["ok"])
            self.assertTrue(article.exists())
            result = asyncio.run(execute_storage_cleanup({"type": "uploads"}, inv, get_db=get_db, runtime_state=None))
            self.assertTrue(result["ok"])
            self.assertFalse(article.exists())
            self.assertTrue(backup.exists() and settings.exists())

    def test_cleanup_keeps_concurrently_replaced_article_references(self):
        original = self.write("uploads/document.pdf")
        replacement = self.write("uploads/replacement.pdf")

        def get_db():
            conn = sqlite3.connect(self.database)
            conn.row_factory = sqlite3.Row
            return conn

        with closing(get_db()) as conn:
            conn.execute("CREATE TABLE articles(id INTEGER, title TEXT, source_localpath TEXT, source_filename TEXT)")
            conn.executemany("INSERT INTO articles VALUES(?, 'document', ?, ?)",
                             [(1, str(original), original.name), (2, None, original.name)])
            conn.commit()

        unlink = Path.unlink

        def replace_reference(path):
            with closing(get_db()) as conn:
                conn.execute("UPDATE articles SET source_localpath=?, source_filename=? WHERE id=1",
                             (str(replacement), replacement.name))
                conn.commit()
            unlink(path)

        with patch.object(Path, "unlink", replace_reference):
            result = asyncio.run(execute_storage_cleanup(
                {"type": "files", "paths": [str(original)]}, self.inventory(), get_db=get_db, runtime_state=None))
        self.assertTrue(result["ok"], result)
        self.assertFalse(original.exists())
        self.assertTrue(replacement.exists())
        with closing(get_db()) as conn:
            records = conn.execute("SELECT source_localpath, source_filename FROM articles ORDER BY id")
            self.assertEqual([tuple(row) for row in records], [(str(replacement), replacement.name), (None, None)])
        self.assertEqual(result["article_count"], 1)

    @patch("backend.storage_inventory.sys.platform", "darwin")
    def test_private_backup_sources_keep_names_out_of_the_report(self):
        base = self.root.parent / "private-backups"
        for name in ("workspace-separation", "material-recovery", "source-sync", "court", "filing", "other"):
            self.write(base / ("2026-" + name) / "sensitive-name.docx")
        report = self.inventory().get_storage_info(compact=True)
        item, = report["items"]
        self.assertEqual(item["raw"], "private_backups")
        self.assertTrue(item["manual_files"])
        self.assertEqual({row["name"] for row in item["breakdown"]}, {
            "工作区迁移", "材料恢复", "源码同步", "法院服务维护", "自动化立案维护", "其他维护备份",
        })
        self.assertNotIn("sensitive-name", json.dumps(report))

    @patch("backend.storage_inventory.sys.platform", "darwin")
    def test_only_matching_runtime_sees_private_archives_and_court_cache(self):
        self.write(self.root.parent / "private-backups/export/private-document.pdf")
        self.write(self.root.parent / "WorkspaceArchive/archive/private-model.pyc")
        self.write(self.root.parent / "unrelated/resume.pdf")
        cache = self.home / "Library/Caches/Stella/PersonalRuntime/data/court_online_service"
        self.write(cache / "browser-profile/Default/Cache/entry")
        self.write(cache / "browser-profiles/acct_0123456789abcdef/Default/Code Cache/js/data")
        self.write(cache / "browser-profile/Default/Downloads/Cache/entry")
        self.write(cache / "browser-profile/Default/Cache/private-document.pdf")
        self.write(cache / "browser-profiles/Downloads/Cache/entry")
        result = self.inventory().get_storage_info()
        self.assertEqual({row["raw"]: row["count"] for row in result["items"]}, {
            "workspace_archive": 1, "private_backups": 1, "court_runtime_data": 3, "browser_runtime_cache": 2,
        })
        self.assertNotIn("private-document", json.dumps(result))
        self.root = self.home / "other"
        self.database = self.root / "legal_kb.db"
        with patch.dict(os.environ, {"LEGAL_KB_DATA_DIR": str(self.root / "data"),
                                     "LEGAL_KB_CONFIG_DIR": str(self.root)}):
            self.assertEqual(self.inventory().get_storage_info()["total"], 0)

    def test_linked_roots_and_unknown_caches_are_not_batch_candidates(self):
        target = self.write(self.home / "unrelated/contract.docx")
        (self.home / "encoder").symlink_to(target.parent, target_is_directory=True)
        self.write(target.parent / "model_quantized.onnx")
        self.write(".swift-module-cache/draft.docx")
        self.write(".cache/case.pdf")
        self.write("data/.cache/source.pyc")
        self.write("backend/__pycache__/contract.pdf")
        self.write("dist/export.zip")
        result = self.inventory().get_storage_info()
        self.assertTrue(all(row["kind"] != "cleanable" for row in result["items"]))
        self.assertEqual(result["total"], 25)

    def test_database_drilldown_distinguishes_case_index_from_ai_history(self):
        self.database = self.root / "example #1.db"
        self.root.mkdir(parents=True)
        with closing(sqlite3.connect(self.database)) as connection:
            for table in ("case_manager_local_file_chunks", "ai_ask_messages", "case_manager_cases",
                          "agent_tasks", "case_manager_prepaid_expenses", "pc_income_records"):
                connection.execute(f"CREATE TABLE {table}(val TEXT)")
                connection.execute(f"INSERT INTO {table} VALUES ('anonymous')")
            connection.commit()
        details = self.inventory().get_main_database_details()
        self.assertEqual({item["group_id"] for item in details["tables"]},
                         {"case_index", "assistant", "case_manager", "personal", "workflow", "prepaid"})
