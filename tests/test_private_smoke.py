"""Exercise the private launcher checks without using an installed profile."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import private_smoke


ROOT = Path(__file__).resolve().parents[1]


class PrivateSmokeTests(unittest.TestCase):
    def test_current_app_starts_serves_and_stops(self):
        private_smoke.verify_candidate(ROOT)

    def test_stale_frontend_is_rejected_before_import(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            frontend = root / "frontend"
            frontend.mkdir()
            for name in ("index.html", "case-manager.html", "app-bootstrap.js", "app-ai-lazy.js",
                         "style.min.css", "app.js", "part.js"):
                (frontend / name).write_text("fixture", encoding="utf-8")
            (frontend / "source-bundles.json").write_text(json.dumps({"app.js": ["part.js"]}))
            with self.assertRaisesRegex(RuntimeError, "app.js.*build:frontend"):
                private_smoke.verify_candidate(root)

    def make_candidate(self, root):
        (root / "scripts").mkdir()
        (root / "backend").mkdir()
        (root / "backend/__init__.py").touch()
        for path in ("scripts/private_smoke.py", "scripts/private_server.py", "scripts/private_reload.py",
                     "restart.py", "backend/private_environment.py"):
            shutil.copyfile(ROOT / path, root / path)

    def test_broken_launcher_blocks_activation_before_app_import(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(private_smoke, "_check_frontend"):
            root = Path(directory)
            self.make_candidate(root)
            for name in ("scripts.private_server", "scripts.private_reload", "restart"):
                path = root / (name.replace(".", "/") + ".py")
                path.write_text("raise ImportError('sensitive fixture detail')", encoding="utf-8")
                with self.subTest(name=name), self.assertRaisesRegex(RuntimeError, name + ".*ImportError"):
                    private_smoke.verify_candidate(root)
                shutil.copyfile(ROOT / path.relative_to(root), path)

    def test_child_is_isolated_and_shutdown_failure_is_redacted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.make_candidate(root)
            (root / "backend/main.py").write_text("""
import os
from pathlib import Path
from fastapi import FastAPI

app = FastAPI()

@app.on_event("startup")
async def start():
    assert "LEGAL_KB_ACCESS_PASSWORD" not in os.environ
    assert "DEEPSEEK_API_KEY" not in os.environ
    assert Path.home() != Path.cwd()
    for key in ("RUNTIME_DIR", "DB_PATH", "DATA_DIR", "PRIVATE_ENV_PATH", "CONFIG_DIR",
                "BACKUP_DIR", "UPLOAD_DIR", "ARTICLE_IMAGE_DIR"):
        Path(os.environ["LEGAL_KB_" + key]).resolve().relative_to(Path.home())
    assert os.environ["COURT_ONLINE_SCHEDULER_DISABLED"] == "1"
    assert os.environ["JUDICIAL_SMS_SCHEDULER_DISABLED"] == "1"

@app.get("/api/server-status")
def status():
    return {"source_status": "current", "restart_required": False}

@app.get("/")
def home():
    return "/static/app-bootstrap.js"

@app.on_event("shutdown")
async def stop():
    raise ValueError("sensitive fixture detail")
""", encoding="utf-8")
            with patch.object(private_smoke, "_check_frontend"), patch.dict(
                os.environ, HOME=str(root), LEGAL_KB_DB_PATH=str(root / "existing.db"),
                LEGAL_KB_ACCESS_PASSWORD="fixture", DEEPSEEK_API_KEY="fixture",
            ):
                with self.assertRaisesRegex(RuntimeError, "关闭服务.*ValueError") as failure:
                    private_smoke.verify_candidate(root)
            self.assertNotIn("sensitive fixture detail", str(failure.exception))
            self.assertFalse((root / "existing.db").exists())

    def test_timeout_is_a_failed_verification(self):
        with patch.object(private_smoke, "_check_frontend"), patch.object(
            subprocess, "run", side_effect=subprocess.TimeoutExpired("probe", 30)
        ) as run:
            with self.assertRaisesRegex(RuntimeError, "超时"):
                private_smoke.verify_candidate(ROOT)
            self.assertGreater(run.call_args.kwargs["timeout"], 0)
