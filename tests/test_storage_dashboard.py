"""Storage management against a disposable inventory and the assembled desktop UI."""
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.storage_inventory import StorageInventory
from backend.storage_routes import create_router


class StorageDashboardTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {
            "LEGAL_KB_BACKUP_DIR": str(self.root / "scheduled"),
            "LEGAL_KB_CONFIG_DIR": str(self.root),
            "LEGAL_KB_DATA_DIR": str(self.root / "data"),
            "STELLA_SEARCH_CACHE_DIR": str(self.root / "indexes"),
        }))
        self.app = FastAPI()
        self.gate = Mock()
        self.app.state.prepare_court_browser_runtime_cache_cleanup = AsyncMock()
        def inventory():
            return StorageInventory(self.root, self.root / "legal_kb.db",
                                    self.root / "uploads", self.root / "article_images")
        def get_db():
            db = sqlite3.connect(":memory:", check_same_thread=False)
            db.row_factory = sqlite3.Row
            db.execute("CREATE TABLE articles(id INTEGER, title TEXT, source_localpath TEXT, source_filename TEXT)")
            return db
        self.app.include_router(create_router(get_db, inventory=inventory, require_remote_management_enabled=self.gate,
                                              runtime_state=self.app.state).router)
        self.client = self.enterContext(TestClient(self.app))
        self.files = self.root / "data/download-center"
        for idx in range(55):
            self.write(f"data/download-center/File-{idx:03}.pdf", 100 + idx)
        self.write("data/download-center/" + "长文件名" * 15 + ".pdf", 80)
        self.write("data/codex-connector/private-name.sqlite3", 1024)

    def write(self, name, size):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as stream:
            stream.truncate(size)
        return path

    def test_compact_inventory_and_authorized_file_pages(self):
        report = self.client.get("/api/storage-info?compact=true").json()
        items = {item["raw"]: item for item in report["items"]}
        self.assertTrue(items["download_records"]["file_pages"])
        self.assertNotIn("file_pages", items["agent_data"])
        self.assertNotIn("files", items["download_records"])
        self.assertEqual(report["total"], report["listed_total"])
        url = "/api/storage/files"
        params = {"category": "download_records"}
        first = self.client.get(url, params=params).json()
        self.gate.assert_called_once()
        self.assertEqual((first["count"], first["pages"], len(first["files"])), (56, 2, 50))
        self.assertEqual(first["size"], items["download_records"]["size"])
        self.assertEqual(first["files"][0]["name"], "data/download-center/File-054.pdf")
        second = self.client.get(url, params={**params, "page": 2}).json()
        self.assertEqual(len(second["files"]), 6)
        match = self.client.get(url, params={**params, "q": "file-008"}).json()
        self.assertEqual((match["count"], match["size"]), (1, 108))
        for category in ("phone_sync", "agent_data", "project_config", "../downloads", "private_backups"):
            self.assertEqual(self.client.get(url, params={"category": category}).status_code, 400)
        self.gate.side_effect = HTTPException(403)
        self.assertEqual(self.client.get(url, params=params).status_code, 403)

    @unittest.skipUnless(os.environ.get("STELLA_RUN_BROWSER_TESTS") == "1", "isolated browser test")
    def test_storage_workspace(self):
        from playwright.sync_api import sync_playwright, expect
        frontend = Path(__file__).resolve().parents[1] / "frontend"
        host = "127.0.0.1:19361"
        writes, errors = [], []
        def serve(route):
            request = route.request
            url = urlsplit(request.url)
            if url.netloc != host:
                return route.abort()
            if url.path == "/":
                return route.fulfill(path=frontend / "index.html")
            if url.path.startswith("/api/storage"):
                if request.method == "POST":
                    writes.append(request.post_data_json)
                    reply = self.client.post(url.path, json=writes[-1])
                else:
                    reply = self.client.get(url.path + "?" + url.query)
                return route.fulfill(status=reply.status_code, json=reply.json())
            if url.path.startswith("/api/"):
                fixtures = {
                    "/api/phone-sync/changes": {"enabled": False},
                    "/api/server-status": {"status": "running"},
                    "/api/articles": {"articles": [], "total": 0},
                    "/api/domains": [], "/api/authors": [], "/api/custom-tags": [],
                    "/api/tag-categories": [], "/api/saved-views": [],
                    "/api/codex/tasks/storage": {"count": 3, "stars": 1, "bytes": 5800},
                    "/api/workbuddy/tasks/storage": {"count": 0, "stars": 0, "bytes": 0},
                }
                return route.fulfill(json=fixtures.get(url.path, {}))
            asset = (frontend / url.path.removeprefix("/static/")).resolve()
            if asset.is_relative_to(frontend) and asset.is_file():
                return route.fulfill(path=asset)
            return route.fulfill(status=404)

        mb = 1024 ** 2
        self.write("legal_kb.db", 236 * mb)
        self.write("data/download-center/order.pdf", 379 * mb)
        self.write("data/backups/manual.db", 142 * mb)
        self.write("data/invoice_auto_collections/receipt.zip", 160 * mb)
        original = self.write("uploads/main.docx", 88 * mb)
        other = self.write("uploads/other.pdf", 412)
        protected = self.write("uploads/邮箱发票/original.pdf", 350)
        self.write("data/contract_previews/example.pdf", 35 * mb)
        self.write("server.log", mb)
        self.write("data/history_backups/old.db", mb)
        program = self.write("backend/__pycache__/example.pyc", 12288)
        browser_file = self.write("data/court_online_service/browser-profile/Default/Cache/data", 222 * mb)
        self.app.state.prepare_court_browser_runtime_cache_cleanup.side_effect = RuntimeError("正在使用")
        driver = sync_playwright().start()
        self.addCleanup(driver.stop)
        webkit = os.getenv("STELLA_TEST_WEBKIT_PATH")
        browser = (driver.webkit.launch(headless=True, executable_path=webkit)
                   if webkit else driver.chromium.launch(headless=True))
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1440, "height": 900},
                                service_workers="block", reduced_motion="reduce")
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.set_default_timeout(6000)
        page.add_init_script("if (top === window) localStorage.setItem('stella.welcome.dismissed.v1', '1')")
        page.route("**/*", serve)
        page.goto("http://" + host + "/?native-shell=1")
        page.wait_for_function("appStartupComplete")
        page.evaluate("""async () => {
          const images = await caches.open('legal-kb-article-images-v1');
          await images.put('/offline-picture', new Response(new Uint8Array(2048)));
          await caches.open('legal-kb-app-shell-fixture');
          const db = await openArticleOfflineDb();
          const tx = db.transaction(ARTICLE_OFFLINE_STORE, 'readwrite');
          for (const key of [ARTICLE_OFFLINE_KEY, ...ARTICLE_OFFLINE_LEGACY_KEYS, 'unrelated']) {
            tx.objectStore(ARTICLE_OFFLINE_STORE).put({articles: []}, key);
          }
          await new Promise(resolve => tx.oncomplete = resolve);
          db.close();
          localStorage.setItem('case-manager-pending-case-ops','untouched');
          localStorage.setItem('legal_kb_pending_knowledge_links','untouched');
          localStorage.setItem('legal_kb_case_research_pending_ops','untouched');
          openSettingsModal('storage');
        }""")
        panel = page.locator("#storage-modal-body")
        batch = panel.locator("#storage-clean-batch")
        expect(panel.locator(".storage-offline-item b")).to_have_text("约 2.0 KiB")
        page.locator("#settings-section-storage").evaluate("node=>node.scrollIntoView({block:'start'})")
        def layout(selector, name):
            el = page.locator(selector)
            self.assertTrue(el.evaluate("""node => [node, ...node.querySelectorAll('button')].every(
                n => !n.clientWidth || n.scrollWidth <= n.clientWidth + 1)"""), name)
            if folder := os.getenv("STELLA_SETTINGS_SCREENSHOTS"):
                page.screenshot(path=Path(folder) / (name + ".png"))
        layout("#storage-modal-body", "overview")
        batch.click()
        dialog = page.locator("#storage-cleanup-dialog")
        expect(dialog.locator("input:checked")).to_have_count(2)
        expect(dialog.locator("input").last).not_to_be_checked()
        self.assertNotIn("上传原件", dialog.inner_text())
        layout("#storage-cleanup-dialog section", "cleanup")
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        expect(batch).to_be_focused()
        self.assertEqual(writes, [])
        for width in (1024, 390, 320):
            page.set_viewport_size({"width": width, "height": 810})
            page.evaluate("setThemeMode('dark')")
            layout("#storage-modal-body", "dark-" + str(width))
            batch.click()
            layout("#storage-cleanup-dialog section", "cleanup-dark-" + str(width))
            dialog.get_by_text("取消", exact=True).click()
        page.set_viewport_size({"width": 1440, "height": 900})
        page.evaluate("setThemeMode('light')")
        panel.locator(".storage-tasks").click()
        expect(page.locator("#task-result-storage")).to_contain_text("收藏 1 条")
        panel.locator("[data-filter=optional]").click()
        expect(panel.locator(".st-system.storage-item")).to_have_count(0)
        query = panel.get_by_role("searchbox")
        query.fill("没有这个储存项目")
        expect(panel.locator(".storage-section-count")).to_contain_text("0 项")
        expect(query).to_be_focused()
        query.fill("")
        panel.locator("[data-filter=all]").click()
        panel.locator(".storage-item").filter(has_text="下载中心").locator("button").first.click()
        details = page.locator("#storage-file-details")
        expect(details.locator("label")).to_have_count(50)
        details.get_by_text("下一页").click()
        expect(details.locator("label")).to_have_count(7)
        details.get_by_role("searchbox").fill("file-008")
        details.get_by_role("searchbox").press("Enter")
        expect(details.locator("label")).to_have_count(1)
        self.assertIn("File-008", details.inner_text())
        page.keyboard.press("Escape")
        batch.click()
        inputs = dialog.locator("input")
        inputs.first.uncheck()
        inputs.nth(1).uncheck()
        expect(dialog.locator(".btn-primary")).to_be_disabled()
        inputs.first.check()
        inputs.nth(1).check()
        dialog.locator(".btn-primary").click()
        expect(dialog.locator("h3")).to_have_text("部分清理完成")
        self.assertIn("正在使用", dialog.inner_text())
        self.assertEqual(writes, [{"type": "cache_batch", "categories": ["browser_runtime_cache", "safe_cache"]}])
        self.assertTrue(browser_file.is_file())
        self.assertFalse(program.exists())
        dialog.get_by_text("完成", exact=True).click()
        expect(panel.locator(".storage-offline-item b")).to_have_text("约 2.0 KiB")
        self.app.state.prepare_court_browser_runtime_cache_cleanup.side_effect = None
        page.evaluate("""() => {
          articleOfflineImageCachePromise = new Promise(resolve => window.finishImages = resolve);
        }""")
        batch.click()
        dialog.locator("input").last.check()
        dialog.locator(".btn-primary").click()
        page.wait_for_function("articleOfflineClearing")
        self.assertFalse(page.evaluate("syncArticleOfflineSnapshot()"))
        page.evaluate("window.finishImages()")
        expect(dialog.locator("h3")).to_have_text("清理完成")
        dialog.get_by_text("完成", exact=True).click()
        expect(batch).to_be_disabled()
        expect(panel.locator(".storage-offline-item b")).to_have_text("约 0 B")
        self.assertEqual(writes[-1]["categories"], ["browser_runtime_cache"])
        self.assertFalse(browser_file.exists())
        self.assertTrue((self.root / "data/backups/manual.db").is_file())
        self.assertTrue(page.evaluate("""async () => (await caches.has('legal-kb-app-shell-fixture')) &&
              localStorage.getItem('case-manager-pending-case-ops') === 'untouched' &&
              localStorage.getItem('legal_kb_case_research_pending_ops') === 'untouched' &&
              localStorage.getItem('legal_kb_pending_knowledge_links') === 'untouched'"""))
        self.assertEqual(page.evaluate("""async () => {
          const db = await openArticleOfflineDb();
          const keys = db.transaction(ARTICLE_OFFLINE_STORE).objectStore(ARTICLE_OFFLINE_STORE).getAllKeys();
          const result = await new Promise(resolve => keys.onsuccess = () => resolve(keys.result));
          db.close();
          return result;
        }"""), ["unrelated"])

        panel.locator(".storage-item").filter(has_text="文章上传原件").locator("button").click()
        uploads = page.locator("#upload-files-overlay")
        expect(uploads.locator(".file-checkbox")).to_have_count(2)
        uploads.get_by_role("searchbox").fill("main.docx")
        expect(uploads.locator("#cleanAllUploadsBtn")).to_be_hidden()
        uploads.locator("#selectAllUploads").check()
        expect(uploads.locator(".file-checkbox:checked")).to_have_count(1)
        uploads.locator("#cleanSelectedBtn").click()
        page.locator('[data-confirm="cancel"]').click()
        self.assertEqual(len(writes), 2)
        original.write_bytes(b"replacement")
        uploads.locator("#cleanSelectedBtn").click()
        page.locator('[data-confirm="accept"]').click()
        expect(panel.locator(".storage-error")).to_contain_text("预览后文件已变动")
        self.assertEqual(writes[-1]["paths"], [str(original)])
        self.assertEqual(original.read_bytes(), b"replacement")
        self.assertTrue(other.exists() and protected.exists())
        self.assertEqual(errors, [])
