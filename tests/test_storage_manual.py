"""Selective cleanup only against a disposable personal runtime."""

from io import BytesIO
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.storage_inventory import StorageInventory
from backend.storage_routes import create_router


class ManualStorageTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.home / "Library/Application Support/Stella/PersonalRuntime"
        self.private = self.root.parent / "private-backups"
        self.data = self.root / "data"
        self.scheduled = self.home / "scheduled"
        self.db = self.root / "legal_kb.db"
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch("backend.storage_inventory.sys.platform", "darwin"))
        self.enterContext(patch.dict(os.environ, {
            "LEGAL_KB_BACKUP_DIR": str(self.scheduled),
            "LEGAL_KB_CONFIG_DIR": str(self.root),
            "LEGAL_KB_DATA_DIR": str(self.data),
            "STELLA_SEARCH_CACHE_DIR": str(self.home / "indexes"),
            "STELLA_CASE_EMBEDDING_DIR": str(self.home / "encoder"),
            "STELLA_KNOWLEDGE_RERANKER_DIR": str(self.home / "ranker"),
        }))
        self.gate = Mock()
        app = FastAPI()
        app.include_router(create_router(
            None, inventory=lambda: StorageInventory(self.root, self.db, self.root / "uploads",
                                                     self.root / "article_images"),
            require_remote_management_enabled=self.gate, runtime_state=None,
        ).router)
        self.client = self.enterContext(TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000)))

    def write(self, name, data=b"test"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def preview(self, category):
        result = self.client.get("/api/storage/files", params={"category": category, "manage": True})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertNotIn(str(self.home), result.text)
        return result.json()["files"]

    def remove(self, category, rows, **extra):
        files = [{"id": f["id"], "revision": f["revision"]} for f in rows]
        return self.client.post("/api/storage/cleanup", json={
            "type": "manual_files", "category": category, "files": files, **extra,
        }).json()

    def test_private_migration_attempts_selectable_without_exposing_names_in_overview(self):
        root = self.private / "workspace-separation-fixture"
        first = self.write(root / "first-attempt/pre-cutover/sensitive.db")
        wal = self.write(first.with_name(first.name + "-wal"))
        second = self.write(root / "second-attempt/pre-cutover/sensitive.db")
        third = self.write(root / "pre-cutover/sensitive.db")
        self.assertNotIn("sensitive", self.client.get("/api/storage-info?compact=true").text)
        self.assertEqual(self.client.get("/api/storage/files?category=private_backups").status_code, 400)
        category = "private_backups"
        rows = self.preview(category)
        self.assertEqual(len(rows), 3)
        self.assertEqual(len({item["group"] for item in rows}), 3)
        self.assertTrue(all(row["cleanable"] and row["reason"] and row["mtime"] for row in rows))
        self.assertEqual((rows[0]["size"], rows[0]["file_count"]), (8, 2))
        result = self.remove(category, [row for row in rows if "attempt" in row["name"]])
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["count"], result["bytes"]), (3, 12))
        self.assertTrue(third.exists())
        self.assertFalse(any(path.exists() for path in (first, wal, second)))

    def test_special_backups_include_archived_sidecars_and_reject_change_to_any_member(self):
        category = "maintenance_backups"
        valid = self.write("data/backups/earlier.db")
        primary = self.write("data/backups/before-hearing-case-numbers-20260101.sqlite3")
        wal = self.write(str(primary) + "-wal")
        active = [self.write(self.db), self.write(str(self.db) + "-wal")]
        rows = self.preview(category)
        self.assertIn("开庭案号同步", rows[0]["group"])
        self.assertEqual(rows[0]["backup_time"], "2026-01-01")
        wal.write_bytes(b"updated")
        self.assertFalse(self.remove(category, rows)["ok"])
        rows = self.preview(category)
        shm = self.write(str(primary) + "-shm")
        self.assertFalse(self.remove(category, rows)["ok"])
        self.assertTrue(all(p.exists() for p in [primary, wal, shm, valid]))
        result = self.remove(category, [self.preview(category)[0]])
        self.assertEqual((result["count"], result["bytes"]), (3, 15))
        self.assertTrue(valid.exists() and all(p.exists() for p in active))
        self.assertFalse(any(p.exists() for p in [primary, wal, shm]))

    def test_unrecognized_snapshot_cannot_be_separated_from_its_transaction_files(self):
        category = "private_backups"
        path = self.write(self.private / "migration/snapshot.db.bak-20261227")
        rows = self.preview(category)
        self.assertTrue(rows[0]["cleanable"])
        wal = self.write(str(path) + "-wal")
        self.assertFalse(self.remove(category, rows)["ok"])
        self.assertFalse(any(row["cleanable"] for row in self.preview(category)))
        self.assertTrue(path.exists() and wal.exists())

    def test_authorization_ids_category_and_links_are_validated_before_unlink(self):
        category = "maintenance_backups"
        first = self.write("data/backups/first.db")
        second = self.write("data/backups/second.db")
        protected = self.write(self.db)
        rows = self.preview(category)
        self.gate.side_effect = HTTPException(403)
        self.assertEqual(self.client.get("/api/storage/files?category=maintenance_backups&manage=true").status_code, 403)
        self.assertEqual(self.client.post("/api/storage/cleanup", json={"type": "manual_files"}).status_code, 403)
        self.gate.side_effect = None
        self.assertFalse(self.remove(category, rows, paths=[str(protected)])["ok"])
        self.assertFalse(self.remove("private_backups", rows)["ok"])
        self.assertFalse(self.remove(category, rows + [rows[0]])["ok"])
        self.assertFalse(self.remove(category, rows + [{"id": "../legal_kb.db", "revision": "0"}])["ok"])
        self.assertTrue(first.exists() and second.exists())
        second.unlink()
        second.symlink_to(protected)
        self.assertFalse(self.remove(category, rows)["ok"])
        self.assertTrue(first.exists() and protected.exists() and second.is_symlink())
        link = first.parent / "linked.db"
        link.hardlink_to(protected)
        current = self.preview(category)
        self.assertTrue(any(not f["cleanable"] for f in current))
        self.assertFalse(self.remove(category, current)["ok"])
        self.assertTrue(first.exists() and link.exists())

    def test_active_directories_nested_in_backup_tree_never_become_targets(self):
        category = "private_backups"
        self.write(self.private / "restore/snapshot.db")
        self.write(self.private / "live/codex-connector/results.sqlite3")
        self.write(self.private / "settings/prefs.json")
        self.write(self.private / "scheduled/databases/legal_kb-20260101-120000.db")
        self.write(self.private / "scheduled/backup-settings.json")
        self.db = self.write(self.private / "database/active.db")
        self.write(self.private / "database/pending.db")
        with patch.dict(os.environ, {
            "LEGAL_KB_DATA_DIR": str(self.private / "live"),
            "LEGAL_KB_CONFIG_DIR": str(self.private / "settings"),
            "LEGAL_KB_BACKUP_DIR": str(self.private / "scheduled"),
        }):
            rows = self.preview(category)
            self.assertEqual([f["name"] for f in rows], ["restore/snapshot.db"])
            self.assertTrue(self.remove(category, rows)["ok"])
        self.assertTrue(self.db.exists())

    def test_only_recognized_business_files_selectable_and_no_user_paths_accepted(self):
        retained = [self.write(name) for name in (
            "data/download-center/records.json", "data/download-center/hidden.json",
            "data/judicial_downloads/browser-profile/Downloads/unrelated.pdf",
            "data/invoice_auto_collections/invoice_settings.json", "data/contract_templates/source.docx",
            "maintenance/check/tool.py",
        )]
        for category, name in (
            ("download_records", "data/download-center/entry/result.pdf"),
            ("judicial_downloads", "data/judicial_downloads/order.pdf"),
            ("invoice_collections", "data/invoice_auto_collections/month/archive.zip"),
            ("contract_previews", "data/contract_previews/preview.docx"),
            ("maintenance_records", "maintenance/check/screenshot.png"),
        ):
            with self.subTest(category=category):
                path = self.write(name)
                rows = self.preview(category)
                eligible = [row for row in rows if row["cleanable"]]
                self.assertEqual(len(eligible), 1)
                if len(rows) > 1:
                    self.assertFalse(self.remove(category, rows)["ok"])
                self.assertTrue(self.remove(category, eligible)["ok"])
                self.assertFalse(path.exists())
        self.assertTrue(all(p.exists() for p in retained))

    def test_final_recheck_before_each_group_and_partial_result(self):
        first = self.write("data/backups/first.db")
        second = self.write("data/backups/second.db")
        category = "maintenance_backups"
        rows = self.preview(category)
        unlink = Path.unlink

        def add_wal(path):
            unlink(path)
            self.write(str(second) + "-wal")

        with patch.object(Path, "unlink", add_wal):
            result = self.remove(category, rows)
        self.assertFalse(result["ok"])
        self.assertEqual((result["count"], result["errors"]), (1, [second.name]))
        self.assertTrue(second.exists())
        self.assertFalse(first.exists())

    @staticmethod
    def reference(row, category="download_records"):
        return {"category": category, "id": row["id"], "revision": row["revision"]}

    def test_pdf_preview_revalidates_the_copy_and_its_identity_on_every_page(self):
        import fitz

        with fitz.open() as doc:
            doc.new_page(width=72, height=72)
            doc.new_page(width=72, height=72)
            data = doc.tobytes()
        path = self.write("data/download-center/A/notice.pdf", data)
        self.write("data/download-center/B/notice.pdf", data)
        first, other = self.preview("download_records")
        self.assertTrue(first["previewable"] and first["revealable"])
        url = "/api/storage/preview"
        params = self.reference(first)
        response = self.client.get(url, params=params)
        self.assertEqual(response.status_code, 200, response.text[:20] if response.status_code != 200 else "")
        self.assertEqual(response.headers["x-preview-pages"], "2")
        self.assertTrue(response.content.startswith(b"\x89PNG"))
        self.assertNotIn("content-disposition", response.headers)
        self.assertIn("no-store", response.headers["cache-control"])
        next_page = dict(preview_id=response.headers["x-preview-id"], page=2)
        self.assertEqual(self.client.get(url, params={**params, **next_page}).status_code, 200)
        self.assertEqual(self.client.get(url, params={**self.reference(other), **next_page}).status_code, 410)
        path.write_bytes(b"changed")
        self.assertEqual(self.client.get(url, params={**params, **next_page}).status_code, 409)

    def test_previews_use_inert_content_and_never_render_active_or_sensitive_files(self):
        from PIL import Image, PngImagePlugin
        from backend.attachment_preview import MAX_PREVIEW_BYTES

        content = BytesIO()
        meta = PngImagePlugin.PngInfo()
        meta.add_text("comment", "hidden source metadata")
        Image.new("RGB", (12, 12), "blue").save(content, "PNG", pnginfo=meta)
        self.write("data/download-center/image.png", content.getvalue())
        self.write("data/download-center/note.md", b"<b>sample</b>")
        self.write("data/download-center/fake.pdf", content.getvalue())
        self.write("data/download-center/view.html", b"<script>test()</script>")
        self.write("data/download-center/records.json", b"[]")
        with self.write("data/download-center/huge.pdf").open("wb") as handle:
            handle.truncate(MAX_PREVIEW_BYTES + 1)
        rows = {Path(row["name"]).name: row for row in self.preview("download_records")}
        url = "/api/storage/preview"
        image = self.client.get(url, params=self.reference(rows["image.png"]))
        self.assertEqual(image.headers["content-type"], "image/png")
        self.assertNotIn(b"hidden source metadata", image.content)
        note = self.client.get(url, params=self.reference(rows["note.md"]))
        self.assertIn("text/plain", note.headers["content-type"])
        self.assertEqual(note.headers["x-content-type-options"], "nosniff")
        for name, status in [("fake.pdf", 415), ("view.html", 415), ("records.json", 409), ("huge.pdf", 413)]:
            self.assertEqual(self.client.get(url, params=self.reference(rows[name])).status_code, status)
        for name in ("view.html", "records.json", "huge.pdf"):
            self.assertFalse(rows[name]["previewable"])
        self.assertFalse(rows["records.json"]["revealable"])
        self.write(self.private / "migration/secret.txt")
        self.write(self.private / "migration/config.json")
        self.write(self.private / "migration/snapshot.db")
        for row in self.preview("private_backups"):
            self.assertTrue(row["revealable"])
            self.assertFalse(row["previewable"])
            params = self.reference(row, "private_backups")
            self.assertEqual(self.client.get(url, params=params).status_code, 415)

    @patch("backend.storage_manual.run_desktop")
    def test_preview_and_reveal_require_local_management_and_reject_unlisted_paths(self, desktop):
        path = self.write("data/download-center/staged/note.txt", b"text")
        reference = self.reference(self.preview("download_records")[0])
        preview, reveal = "/api/storage/preview", "/api/storage/reveal"
        self.gate.side_effect = HTTPException(403)
        self.assertEqual(self.client.get(preview, params=reference).status_code, 403)
        self.assertEqual(self.client.post(reveal, json=reference).status_code, 403)
        self.gate.side_effect = None
        for headers in ({"origin": "https://example.org"}, {"host": "other.example.org"},
                        {"x-forwarded-for": "127.0.0.1"}, {"sec-fetch-site": "cross-site"}):
            self.assertEqual(self.client.get(preview, params=reference, headers=headers).status_code, 403)
            self.assertEqual(self.client.post(reveal, json=reference, headers=headers).status_code, 403)
        extra = {**reference, "path": str(self.db)}
        self.assertEqual(self.client.get(preview, params=extra).status_code, 400)
        self.assertEqual(self.client.post(reveal, json=extra).status_code, 400)
        desktop.assert_not_called()
        localhost = "http://localhost:8000"
        self.assertEqual(self.client.get(localhost + preview, params=reference).status_code, 200)
        result = self.client.post(localhost + reveal, json=reference, headers={"origin": localhost})
        self.assertEqual(result.json(), {"ok": True})
        desktop.assert_called_once()
        self.assertEqual(desktop.call_args.args[0], ["open", "-R", str(path)])
        path.unlink()
        path.symlink_to(self.write(self.db))
        self.assertEqual(self.client.get(preview, params=reference).status_code, 409)
        self.assertEqual(self.client.post(reveal, json=reference).status_code, 409)
        desktop.assert_called_once()

    @patch("backend.storage_manual.run_desktop")
    def test_reveal_backup_rechecks_companion_files(self, desktop):
        primary = self.write("data/backups/old.db")
        wal = self.write(str(primary) + "-wal")
        ref = self.reference(self.preview("maintenance_backups")[0], "maintenance_backups")
        self.assertEqual(self.client.post("/api/storage/reveal", json=ref).status_code, 200)
        self.assertEqual(desktop.call_args.args[0], ["open", "-R", str(primary)])
        wal.write_bytes(b"changed")
        self.assertEqual(self.client.post("/api/storage/reveal", json=ref).status_code, 409)
        desktop.assert_called_once()

    @patch("backend.platform_files.subprocess.run")
    def test_reveal_handles_explorer_handoff_and_reports_desktop_failures(self, run):
        target = self.write("data/download-center/staged/sample.pdf")
        ref = self.reference(self.preview("download_records")[0])
        for platform, code, status in (("darwin", 1, 500), ("win32", 1, 200), ("win32", 2, 500)):
            with patch("backend.storage_manual.sys.platform", platform):
                run.return_value = subprocess.CompletedProcess([], code)
                response = self.client.post("/api/storage/reveal", json=ref)
                self.assertEqual(response.status_code, status, response.text)
                expected = (["explorer.exe", "/select," + str(target)] if platform == "win32"
                            else ["open", "-R", str(target)])
                self.assertEqual(run.call_args.args[0], expected)
