"""Runtime/source version checks shared by the backend and its supervisor.

The private macOS service is long-lived, so a changed file must never silently
leave an older Python process serving requests.  Keep this module dependency
free: it is imported by both ``backend.main`` and the LaunchAgent entrypoint.
The supervisor intentionally watches this module too.
"""

from __future__ import annotations

import hashlib
import os
import stat
import threading
import time
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path


WATCHED_SUFFIXES = frozenset({
    ".command", ".css", ".html", ".js", ".json", ".plist", ".py", ".sh", ".swift",
})
WATCHED_ROOTS = ("backend", "frontend", "native-shell", "scripts")
WATCHED_FILES = (
    "app_entry.py",
    "restart.py",
    "start.py",
    "package.json",
    "package-lock.json",
    ".env.private",
)
IGNORED_PARTS = frozenset({
    ".git", ".mypy_cache", ".pytest_cache", ".venv", "__pycache__", "node_modules",
    "article_images", "browser-profile", "browser_profiles", "browser-profiles",
    "court_online_service", "contract_previews", "contract_templates", "judicial_downloads",
    "build", "data", "legal_kb.db", "logs", "uploads",
})


def _watched_source_metadata(base_dir: Path) -> dict[Path, os.stat_result]:
    if any(part in IGNORED_PARTS for part in base_dir.parts):
        return {}
    files: dict[Path, os.stat_result] = {}
    for relative_root in WATCHED_ROOTS:
        root = base_dir / relative_root
        for directory, children, filenames in os.walk(root, followlinks=False):
            children[:] = [name for name in children if name not in IGNORED_PARTS
                           and not name.startswith('.')]
            for name in filenames:
                if name != ".env.private" and os.path.splitext(name)[1].lower() not in WATCHED_SUFFIXES:
                    continue
                path = Path(directory, name)
                try:
                    info = path.lstat()
                except OSError:
                    continue
                if stat.S_ISREG(info.st_mode):
                    files[path] = info
    for relative_path in WATCHED_FILES:
        path = base_dir / relative_path
        try:
            info = path.stat()
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode):
            files[path.resolve()] = info
    return files


def watched_source_files(base_dir: Path) -> list[Path]:
    """Return deterministic source/config files that require a reload."""
    return sorted(_watched_source_metadata(Path(base_dir).resolve()), key=str)


def source_fingerprint(base_dir: Path) -> str:
    """Fingerprint source metadata without reading runtime/user data."""
    base_dir = Path(base_dir).resolve()
    digest = hashlib.sha256()
    files = _watched_source_metadata(base_dir)
    for path in sorted(files, key=str):
        info = files[path]
        try:
            relative = path.relative_to(base_dir).as_posix()
        except ValueError:
            relative = str(path)
        digest.update(relative.encode("utf-8", "replace"))
        digest.update(b"\0")
        digest.update(str(info.st_mtime_ns).encode("ascii"))
        digest.update(b":")
        digest.update(str(info.st_size).encode("ascii"))
        digest.update(b"\0")
    return digest.hexdigest()[:16]


def source_status(base_dir: Path, runtime_version: str) -> dict[str, object]:
    """Return the additive status fields exposed by ``/api/server-status``."""
    disk_version = source_fingerprint(base_dir)
    current = bool(runtime_version) and runtime_version == disk_version
    return {
        "runtime_source_version": runtime_version,
        "disk_source_version": disk_version,
        "source_status": "current" if current else "stale",
        "restart_required": not current,
    }


class SourceMonitor:
    """One background sampler; request handlers never walk the filesystem.

    Status fails closed if sampling stops. The supervisor still restarts a
    changed process; the bounded detection window is one sampling interval.
    """
    def __init__(self, base_dir: Path, runtime_version: str, interval: float = 1.5):
        self.base_dir = Path(base_dir)
        self.runtime_version = runtime_version
        self.interval = interval
        self._disk_version = runtime_version
        self._checked = time.monotonic()
        self._lock = threading.Lock()
        self._refresh_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._on_sample: Callable[[str], None] | None = None

    def start(self, *, on_sample: Callable[[str], None] | None = None):
        with self._lock:
            if on_sample is not None:
                self._on_sample = on_sample
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name='stella-source-monitor', daemon=True)
            self._thread.start()

    def refresh(self):
        with self._refresh_lock:
            version = source_fingerprint(self.base_dir)
            with self._lock:
                self._disk_version = version
                self._checked = time.monotonic()
                on_sample = self._on_sample
            if on_sample is not None:
                on_sample(version)

    def _run(self):
        while not self._stop.is_set():
            try:
                self.refresh()
            except OSError:
                pass  # Expired samples become unavailable, never silently current.
            self._stop.wait(self.interval)

    def status(self, runtime_version=None):
        with self._lock:
            runtime = self.runtime_version if runtime_version is None else runtime_version
            fresh = time.monotonic() - self._checked < max(10.0, self.interval * 4)
            disk = self._disk_version
        current = fresh and bool(runtime) and runtime == disk
        return {'runtime_source_version': runtime, 'disk_source_version': disk,
                'source_status': ('current' if current else 'stale') if fresh else 'unavailable',
                'restart_required': not current}

    def close(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)


@lru_cache(maxsize=1)
def application_source_monitor(base_dir: Path) -> SourceMonitor:
    """Share the source revision and samples with the private launcher."""
    return SourceMonitor(base_dir, source_fingerprint(base_dir))
