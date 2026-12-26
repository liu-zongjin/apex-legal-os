"""Exercise the management endpoint with a temporary inventory and a fake browser."""

import asyncio
import os
import tempfile
import threading
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException

from backend.storage_inventory import StorageInventory
from backend.storage_routes import create_router


class CacheBatchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root = base / "runtime"
        self.data = base / "services"
        self.profile = self.data / "court_online_service/browser-profiles/acct_0123456789abcdef/Default"
        self.enterContext(patch.dict(os.environ, {
            "LEGAL_KB_DATA_DIR": str(self.data),
            "LEGAL_KB_CONFIG_DIR": str(base / "config"),
            "LEGAL_KB_BACKUP_DIR": str(base / "scheduled"),
        }))
        self.inventory = StorageInventory(self.root, self.root / "legal_kb.db",
                                          self.root / "uploads", self.root / "article_images")
        self.gate = Mock()
        self.state = SimpleNamespace(prepare_court_browser_runtime_cache_cleanup=AsyncMock())
        self.cleanup = create_router(None, inventory=lambda: self.inventory,
                                     require_remote_management_enabled=self.gate,
                                     runtime_state=self.state).cleanup_storage

    def write(self, name, data=b"fixture"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def batch(self, categories, **extra):
        body = {"type": "cache_batch", "categories": categories, **extra}
        return self.cleanup(SimpleNamespace(json=AsyncMock(return_value=body)))

    async def test_authorization_and_all_category_validation_precede_any_changes(self):
        item = self.write("backend/__pycache__/service.pyc")
        self.write(self.profile / "Cache/data")
        self.gate.side_effect = HTTPException(403)
        with self.assertRaises(HTTPException):
            await self.batch(["safe_cache"])
        self.gate.side_effect = None
        for categories in (None, [], "safe_cache", [["safe_cache"]], ["safe_cache", {}],
                           ["safe_cache", "safe_cache"], ["safe_cache", "uploads"],
                           ["browser_runtime_cache", "runtime_logs"], ["safe_cache", "dist"],
                           ["safe_cache", "temp_files"], ["safe_cache", "../outputs"]):
            with self.subTest(categories=categories):
                result = await self.batch(categories)
                self.assertFalse(result["ok"])
                self.assertEqual(result["bytes"], 0)
                self.assertEqual(result["results"], [])
        self.assertFalse((await self.batch(["safe_cache"], paths=[str(item)]))["ok"])
        self.assertTrue(item.exists())
        self.state.prepare_court_browser_runtime_cache_cleanup.assert_not_awaited()

    async def test_totals_match_inventory_and_business_files_survive(self):
        caches = [
            self.write(self.profile / "Cache/Cache_Data/entry", b"123"),
            self.write(self.profile / "Code Cache/js/data", b"45"),
            self.write("backend/__pycache__/service.pyc", b"6789"),
            self.write(".swift-module-cache/UUID/Module.pcm", b"10"),
        ]
        protected = [self.write(name) for name in (
            self.profile / "Cookies", self.profile / "Downloads/Cache/record",
            self.profile / "Cache/contract.pdf", "backend/__pycache__/source.docx",
            ".swift-module-cache/UUID/user.db", "data/.cache/contract.pdf",
            "article_images/.cache/preview.png", "uploads/__pycache__/original.pyc",
            "pending_tasks.db", "legal_kb.db", "legal_kb.db-wal",
            "data/history_backups/old.db", "dist/output.zip", "logs/server.log",
            "outputs/export.xlsx", ".tmp/draft.txt",
        )]
        before = self.inventory.get_storage_info()["total"]
        categories = ["swift_cache", "browser_runtime_cache", "safe_cache"]
        result = await self.batch(categories)
        self.assertTrue(result["ok"], result)
        self.assertEqual([row["type"] for row in result["results"]], categories)
        self.assertEqual([(row["count"], row["bytes"]) for row in result["results"]],
                         [(1, 2), (2, 5), (1, 4)])
        self.assertEqual((result["count"], result["bytes"]), (4, 11))
        self.assertEqual(before - self.inventory.get_storage_info()["total"], 11)
        self.assertTrue(all(not p.exists() for p in caches))
        self.assertTrue(all(p.read_bytes() == b"fixture" for p in protected))
        self.assertEqual((await self.batch(categories))["count"], 0)
        self.state.prepare_court_browser_runtime_cache_cleanup.assert_awaited_once()

    async def test_busy_or_unmanaged_browser_is_skipped_without_blocking_other_categories(self):
        browser = self.write(self.profile / "Cache/data")
        self.state.prepare_court_browser_runtime_cache_cleanup.side_effect = RuntimeError("正在使用中")
        safe = self.write("backend/__pycache__/cache.pyc")
        swift = self.write(".swift-module-cache/Module.pcm")
        result = await self.batch(["browser_runtime_cache", "safe_cache"])
        self.assertFalse(result["ok"])
        self.assertIn("正在使用中", result["results"][0]["message"])
        self.assertTrue(result["results"][1]["ok"])
        self.assertEqual((result["count"], result["bytes"]), (1, 7))
        self.assertFalse(safe.exists())
        self.assertTrue(swift.exists())
        del self.state.prepare_court_browser_runtime_cache_cleanup
        self.assertFalse((await self.batch(["browser_runtime_cache"]))["ok"])
        self.assertTrue(browser.exists())

    async def test_rechecks_revision_and_links_and_never_recursively_deletes(self):
        changed = self.write(self.profile / "Cache/data")
        stable = self.write(self.profile / "Cache/index")
        retained = self.write("uploads/retained")
        alias = self.profile / "Cache/link"
        alias.symlink_to(retained)
        moved = self.write(".swift-module-cache/old/Module.pcm")
        outside = self.root.parent / "moved"

        async def prepare():
            changed.write_bytes(b"new content")
            self.write(self.profile / "Cache/new")
            moved.parent.rename(outside)
            moved.parent.symlink_to(outside, target_is_directory=True)

        self.state.prepare_court_browser_runtime_cache_cleanup = prepare
        result = await self.batch(["browser_runtime_cache", "swift_cache"])
        self.assertFalse(result["ok"])
        self.assertEqual((result["count"], result["bytes"]), (1, 7))
        self.assertFalse(stable.exists())
        self.assertEqual(changed.read_bytes(), b"new content")
        self.assertEqual((self.profile / "Cache/new").read_bytes(), b"fixture")
        self.assertTrue(alias.is_symlink())
        self.assertEqual(retained.read_bytes(), b"fixture")
        self.assertEqual((outside / "Module.pcm").read_bytes(), b"fixture")

    async def test_legacy_and_batch_dont_overlap_and_browser_stays_locked_during_cleanup(self):
        cache = self.write(self.profile / "Cache/entry")
        python_cache = self.write("backend/__pycache__/cache.pyc")
        entered, resume = asyncio.Event(), asyncio.Event()
        events = []

        @asynccontextmanager
        async def context():
            events.append(("opened", cache.exists()))
            entered.set()
            await resume.wait()
            yield
            events.append(("closed", cache.exists()))

        self.state.court_browser_cache_cleanup_context = context
        active = asyncio.create_task(self.batch(["browser_runtime_cache"]))
        await asyncio.wait_for(entered.wait(), timeout=5)
        try:
            request = SimpleNamespace(json=AsyncMock(return_value={"type": "safe_cache"}))
            self.assertFalse((await self.cleanup(request))["ok"])
            self.assertFalse((await self.batch(["safe_cache"]))["ok"])
            self.assertTrue(python_cache.exists())
        finally:
            resume.set()
        self.assertTrue((await active)["ok"])
        self.assertEqual(events, [("opened", True), ("closed", False)])
        self.assertTrue((await self.cleanup(request))["ok"])
        self.assertFalse(python_cache.exists())

    async def test_request_cancellation_holds_the_lock_until_file_deletion_finishes(self):
        cache = self.write(self.profile / "Cache/entry")
        loop = asyncio.get_running_loop()
        started, resume = asyncio.Event(), threading.Event()
        browser_lock = asyncio.Lock()
        unlink = Path.unlink

        @asynccontextmanager
        async def context():
            async with browser_lock:
                yield

        def pause(path):
            if path == cache:
                loop.call_soon_threadsafe(started.set)
                if not resume.wait(timeout=5):
                    raise AssertionError("worker was never released")
            unlink(path)

        self.state.court_browser_cache_cleanup_context = context
        with patch.object(Path, "unlink", pause):
            active = asyncio.create_task(self.batch(["browser_runtime_cache"]))
            await asyncio.wait_for(started.wait(), timeout=5)
            try:
                for _ in range(2):
                    active.cancel()
                    done, _pending = await asyncio.wait([active], timeout=0.05)
                    self.assertFalse(done)
                    self.assertTrue(browser_lock.locked())
                    self.assertFalse((await self.batch(["safe_cache"]))["ok"])
            finally:
                resume.set()
            with self.assertRaises(asyncio.CancelledError):
                await active
        self.assertFalse(browser_lock.locked())
        self.assertFalse(cache.exists())
        self.assertTrue((await self.batch(["safe_cache"]))["ok"])
