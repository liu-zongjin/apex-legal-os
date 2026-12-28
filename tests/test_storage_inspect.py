"""Read-only file actions on legacy storage listings, with a simulated desktop."""
from io import BytesIO
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from backend.backup_management import backup_revision
from backend.storage_exports import file_revision
from backend.storage_inventory import StorageInventory
from backend.storage_routes import create_router


class ListedFileTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {
            "LEGAL_KB_BACKUP_DIR": str(self.root / "scheduled"),
            "LEGAL_KB_CONFIG_DIR": str(self.root),
            "LEGAL_KB_DATA_DIR": str(self.root / "data"),
            "STELLA_SEARCH_CACHE_DIR": str(self.root / "cache"),
        }))
        self.enterContext(patch("backend.storage_manual.sys.platform", "darwin"))
        self.desktop = self.enterContext(patch("backend.storage_manual.run_desktop"))
        self.source = StorageInventory(self.root, self.root / "legal_kb.db",
                                       self.root / "uploads", self.root / "article_images")

        def get_db():
            db = sqlite3.connect(":memory:")
            db.execute("CREATE TABLE articles(id,title,source_localpath,source_filename)")
            return db

        app = FastAPI()
        app.include_router(create_router(get_db, inventory=lambda: self.source,
                                          require_remote_management_enabled=Mock(), runtime_state=None).router)
        self.client = self.enterContext(TestClient(app, base_url="http://127.0.0.1:8000",
                                                   client=("127.0.0.1", 12345)))

    def write(self, name, data=b"fixture"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def rows(self, category):
        if category in ("temp_files", "review_artifacts"):
            result = self.client.get("/api/storage-info?compact=true").json()
            item = next(row for row in result["items"] if row["raw"] == category)
            return item["temporary_items" if category == "temp_files" else "files"]
        url = {"runtime_logs": "logs", "outputs": "exports", "history_backups": "history-backups",
               "uploads": "uploads"}[category]
        return self.client.get("/api/storage/" + url).json()["files"]

    def reference(self, category, row):
        return {"category": category, "id": row["id"], "revision": row["revision"]}

    def test_reassigned_outputs_are_no_longer_downloadable_or_deletable(self):
        original = self.write("outputs/active/brief.docx")
        export = self.write("outputs/copy.docx")
        rows = self.rows("outputs")
        self.assertEqual(len(rows), 2)
        for root in ("upload_dir", "data_dir", "backup_dir"):
            with self.subTest(root=root), patch.object(self.source, root, original.parent):
                self.assertEqual([row["name"] for row in self.rows("outputs")], ["copy.docx"])
                self.assertEqual(self.client.get("/api/storage/exports/download",
                                 params={"name": "active/brief.docx"}).status_code, 404)
                result = self.client.post("/api/storage/cleanup", json={"type": "export_files", "files": rows})
                self.assertFalse(result.json()["ok"])
                self.assertTrue(original.exists() and export.exists())
        with patch.object(self.source, "upload_dir", original.parent):
            result = self.client.post("/api/storage/cleanup", json={"type": "export_files", "files": self.rows("outputs")})
            self.assertTrue(result.json()["ok"])
            self.assertFalse(export.exists())
            self.assertTrue(original.exists())

    def test_temporary_group_must_not_include_an_unlisted_upload(self):
        shot = self.write(".tmp/system-messages-ui/shot.png")
        original = self.write(".tmp/system-messages-ui/files/brief.docx")
        before, = self.rows("temp_files")
        self.assertTrue(before["cleanable"])
        with patch.object(self.source, "upload_dir", original.parent):
            current, = self.rows("temp_files")
            self.assertFalse(current["cleanable"])
            result = self.client.post("/api/storage/cleanup", json={"type": "temp_files", "items": [before]})
            self.assertFalse(result.json()["ok"])
        self.assertTrue(shot.exists() and original.exists())

    def test_preview_and_reveal_follow_the_existing_lists(self):
        image = BytesIO()
        Image.new("RGB", (2, 2)).save(image, "PNG")
        files = {
            "uploads": self.write("uploads/原件.txt"),
            "outputs": self.write("outputs/甲组/记录.md"),
            "review_artifacts": self.write("data/dossier-ui-review/completed-1440-light.png", image.getvalue()),
            "temp_files": self.write(".tmp/admin-1440-light.png", image.getvalue()),
            "history_backups": self.write("data/history_backups/rollback.db"),
            "runtime_logs": self.write("logs/app.log.1"),
        }
        for category, path in files.items():
            with self.subTest(category=category):
                row, = self.rows(category)
                self.assertTrue(row["revealable"])
                if category in {"history_backups", "uploads"}:
                    self.assertEqual(row["revision"], backup_revision(path.stat()))
                if category == "outputs":
                    self.assertEqual(row["revision"], file_revision(path))
                ref = self.reference(category, row)
                result = self.client.get("/api/storage/preview", params=ref)
                if category in {"history_backups", "runtime_logs"}:
                    self.assertFalse(row["previewable"])
                    self.assertEqual(result.status_code, 415)
                else:
                    self.assertTrue(row["previewable"])
                    self.assertEqual(result.status_code, 200, result.content[:100])
                    if path.suffix == ".png":
                        self.assertEqual(result.headers["content-type"], "image/png")
                    else:
                        self.assertEqual(result.content, b"fixture")
                self.assertEqual(self.client.post("/api/storage/reveal", json=ref).status_code, 200)
                self.assertEqual(self.desktop.call_args.args[0], ["open", "-R", str(path)])
                self.assertTrue(path.exists())

    def test_only_known_temporary_rows_and_no_process_markers(self):
        folder = self.write(".tmp/system-messages-ui/shot.png").parent
        self.write(".tmp/unrecognized.txt")
        self.write(".tmp/document-branding-ui/rollback.sql")
        self.write("server.pid")
        rows = self.rows("temp_files")
        self.assertEqual(len(rows), 3)
        for category, row in [("temp_files", r) for r in rows] + [("runtime_logs", self.rows("runtime_logs")[0])]:
            ref = self.reference(category, row)
            self.assertFalse(row["previewable"])
            allowed = row["name"].endswith("system-messages-ui")
            self.assertEqual(row["revealable"], allowed)
            self.assertEqual(self.client.post("/api/storage/reveal", json=ref).status_code, 200 if allowed else 409)
            if allowed:
                self.write(".tmp/system-messages-ui/changed.txt")
                self.assertEqual(self.client.post("/api/storage/reveal", json=ref).status_code, 409)
        self.desktop.assert_called_once()
        self.assertEqual(self.desktop.call_args.args[0], ["open", "-R", str(folder)])

    def test_cannot_substitute_paths_categories_or_changed_files(self):
        path = self.write("uploads/original.txt")
        self.write("uploads/case-entry-resources/private.txt")
        row, = self.rows("uploads")
        ref = self.reference("uploads", row)
        for forged in ({**ref, "category": "outputs"}, {**ref, "id": str(path)}, {**ref, "revision": "old"}):
            self.assertGreaterEqual(self.client.post("/api/storage/reveal", json=forged).status_code, 400)
        path.write_bytes(b"changed after listing")
        self.assertEqual(self.client.get("/api/storage/preview", params=ref).status_code, 409)
        self.assertEqual(self.client.post("/api/storage/reveal", json=ref).status_code, 409)
        new = self.reference("uploads", self.rows("uploads")[0])
        path.rename(self.root / "secret.txt")
        path.hardlink_to(self.root / "secret.txt")
        self.assertFalse(self.rows("uploads")[0]["previewable"])
        self.assertFalse(self.rows("uploads")[0]["revealable"])
        self.assertEqual(self.client.get("/api/storage/preview", params=new).status_code, 409)
        self.desktop.assert_not_called()
