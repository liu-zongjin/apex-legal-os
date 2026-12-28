"""Only the current derived index and verified, reinstallable weights are disposable."""
from contextlib import closing
import hashlib
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend import case_embeddings, knowledge_reranker, knowledge_search
from backend.storage_inventory import StorageInventory
from backend.storage_rebuild import clean_rebuildable, rebuild_preview
from backend.storage_routes import create_router


class SearchCleanupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)}))
        for name in ("STELLA_CASE_EMBEDDING_DIR", "STELLA_KNOWLEDGE_RERANKER_DIR", "STELLA_SEARCH_CACHE_DIR"):
            os.environ.pop(name, None)
        base = self.root / ("StellaSource" if os.name == "nt" else "Library/Application Support/Stella/PersonalRuntime")
        base.mkdir(parents=True)
        self.inventory = StorageInventory(base, base / "source.db", base / "uploads", base / "images")
        self.db = self.enterContext(closing(sqlite3.connect(self.inventory.db_path)))
        self.db.execute("CREATE TABLE articles(id INTEGER PRIMARY KEY,title,summary,content)")
        self.db.execute("INSERT INTO articles VALUES(1,'标题','','正文')")
        self.db.commit()
        self.enterContext(patch.object(knowledge_search, "_MANAGERS", {}))
        self.index = knowledge_search.index_for(self.db)
        self.addCleanup(self.index.close)
        self.index.encoder = lambda batch: [[1.0] * 2048 for _ in batch]
        self.index.reranker = None

    def preview(self, category="search_index"):
        result = rebuild_preview(self.inventory, category)
        self.assertFalse(result["blocked_reason"], result)
        self.assertTrue(result["revision"])
        self.assertNotIn(str(self.root), str(result))
        return {"type": "rebuildable", "category": category, "revision": result["revision"]}

    def test_compact_index_and_rebuild_on_demand(self):
        self.index.refresh()
        self.index.dirty = False
        self.index.last_run = time.monotonic()
        other = self.index.path.with_name("other.sqlite3")
        other.write_bytes(b"other")
        size = self.index.path.stat().st_size
        body = self.preview()
        self.assertFalse(Path(str(self.index.path) + "-wal").exists())
        result = clean_rebuildable(self.inventory, body)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["bytes"], size - self.index.path.stat().st_size)
        self.assertGreater(result["bytes"], 0)
        self.assertTrue(self.index.dirty)
        self.assertFalse(clean_rebuildable(self.inventory, body)["ok"])
        self.assertEqual(self.db.execute("SELECT content FROM articles").fetchone()[0], "正文")
        self.assertEqual(other.read_bytes(), b"other")
        with closing(self.index.connect()) as db:
            for name in ("documents", "chunks", "chunk_fts"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {name}").fetchone()[0], 0)
        self.index.schedule()
        worker = self.index.thread
        if worker:
            worker.join(timeout=5)
        self.assertFalse(self.index.error)
        with closing(self.index.connect()) as db:
            self.assertEqual(db.execute("SELECT vector_ready FROM documents").fetchone()[0], 1)

    def test_refuse_busy_or_changed_index_and_foreign_tables(self):
        self.index.refresh()
        body = self.preview()
        with patch.object(self.index, "thread", object()):
            self.assertFalse(clean_rebuildable(self.inventory, body)["ok"])
        with closing(self.index.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            self.assertFalse(clean_rebuildable(self.inventory, body)["ok"])
            db.execute("UPDATE documents SET digest='changed'")
            db.commit()
        self.assertFalse(clean_rebuildable(self.inventory, body)["ok"])
        with closing(self.index.connect()) as db:
            db.execute("CREATE TABLE unrelated(private_note)")
        self.assertFalse(rebuild_preview(self.inventory, "search_index")["revision"])
        with closing(self.index.connect()) as db:
            self.assertEqual(db.execute("SELECT digest FROM documents").fetchone()[0], "changed")

    def test_refuse_custom_and_linked_resources(self):
        self.index.refresh()
        with patch.dict(os.environ, {"STELLA_SEARCH_CACHE_DIR": str(self.index.path.parent)}):
            self.assertFalse(rebuild_preview(self.inventory, "search_index")["revision"])
        with patch.object(self.inventory, "db_path", self.index.path), \
                patch.object(knowledge_search, "CorpusIndex", return_value=self.index):
            self.assertFalse(rebuild_preview(self.inventory, "search_index")["revision"])
        copy = self.index.path.with_suffix(".old")
        self.index.path.rename(copy)
        try:
            self.index.path.symlink_to(copy)
        except OSError:
            self.skipTest("Symbolic links unavailable on this platform")
        self.assertFalse(rebuild_preview(self.inventory, "search_index")["revision"])
        self.assertTrue(copy.exists())

    def test_foreign_columns_preserve_unrecognized_data(self):
        self.index.refresh()
        with closing(self.index.connect()) as db:
            db.execute("ALTER TABLE documents ADD COLUMN private_notes TEXT")
            db.execute("UPDATE documents SET private_notes='keep'")
            db.commit()
        self.assertFalse(rebuild_preview(self.inventory, "search_index")["revision"])
        with closing(self.index.connect()) as db:
            self.assertEqual(db.execute("SELECT private_notes FROM documents").fetchone()[0], "keep")

    def test_management_gate_and_two_step_cleanup(self):
        self.index.refresh()
        gate = Mock()
        app = FastAPI()
        app.include_router(create_router(
            lambda: self.db, inventory=lambda: self.inventory,
            require_remote_management_enabled=gate, runtime_state=app.state,
        ).router)
        url = "/api/storage/files?manage=true&category=search_index"
        cleanup = "/api/storage/cleanup"
        with TestClient(app) as client:
            payload = client.get(url).json()
            self.assertEqual(payload["count"], 1)
            self.assertIn("重建", payload["warning"])
            body = {"type": "rebuildable", "category": "search_index", "revision": payload["revision"]}
            gate.side_effect = HTTPException(403)
            self.assertEqual(client.get(url).status_code, 403)
            self.assertEqual(client.post(cleanup, json=body).status_code, 403)
            gate.side_effect = None
            self.assertTrue(client.post(cleanup, json=body).json()["ok"])
            self.assertFalse(client.post(cleanup, json=body).json()["ok"])

    def test_only_pinned_model_files_are_removed_and_dependencies_survive(self):
        digest = hashlib.sha256(b"verified").hexdigest()
        encoder = case_embeddings.model_directory()
        ranker = knowledge_reranker.directory()
        files = [encoder / "model_quantized.onnx", encoder / "vocab.txt",
                 ranker / "model_quantized.onnx", ranker / "tokenizer.json"]
        dep = ranker / "python/library"
        unknown = encoder / "notes.txt"
        for path in files + [dep, unknown]:
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(b"verified")
        category = "search_models"
        self.assertFalse(rebuild_preview(self.inventory, category)["revision"])
        self.enterContext(patch.multiple(case_embeddings, MODEL_SHA256=digest, VOCAB_SHA256=digest, _ENCODER=object()))
        self.enterContext(patch.multiple(knowledge_reranker, FILES=dict.fromkeys(knowledge_reranker.FILES, digest),
                                         _MODEL=object()))
        with patch.dict(os.environ, {"STELLA_CASE_EMBEDDING_DIR": str(encoder)}):
            self.assertFalse(rebuild_preview(self.inventory, category)["revision"])
        body = self.preview(category)
        for bad in ({**body, "paths": [str(unknown)]}, {**body, "category": "database_sidecars"},
                    {**body, "revision": ""}, {**body, "category": []}):
            self.assertFalse(clean_rebuildable(self.inventory, bad)["ok"])
        with case_embeddings._INSTALL_LOCK:
            self.assertFalse(clean_rebuildable(self.inventory, body)["ok"])
        files[-1].write_bytes(b"foreign")
        self.assertFalse(clean_rebuildable(self.inventory, body)["ok"])
        self.assertTrue(all(p.is_file() for p in files))
        files[-1].unlink()
        files[-1].write_bytes(b"verified")
        self.assertFalse(clean_rebuildable(self.inventory, body)["ok"])
        result = clean_rebuildable(self.inventory, self.preview(category))
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["count"], result["bytes"]), (4, 32))
        self.assertIsNone(case_embeddings._ENCODER)
        self.assertIsNone(knowledge_reranker._MODEL)
        self.assertTrue(dep.exists() and unknown.exists())
        self.assertFalse(any(p.exists() for p in files))
