"""Validated, replaceable code for the source-connected private Mac service.

Only the running copy is used for imports and static files. The editor's tree
can be incomplete for minutes. No profile or private configuration goes here.
"""
from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path
import shutil
import socket
import stat
import sys
import tempfile
import threading
import time

from scripts.private_server import REVISION, STORE, _execute, _marker

LOG = logging.getLogger("legal_kb.source_watch")
SETTLE_SECONDS = 3.0
TRANSITION_SECONDS = 30.0
SERVICE_FILES = ("restart.py", "scripts/private_server.py", "scripts/private_reload.py", "scripts/private_smoke.py")
ASSETS = {
    "backend": {".py", ".swift", ".docx"},
    "frontend": {".html", ".js", ".css", ".json", ".md", ".webmanifest", ".woff", ".woff2", ".wasm",
                 ".png", ".jpg", ".jpeg", ".webp", ".svg", ".ico", ".mp4"},
    "fada-wang": {".html", ".py"},
}


def _files(root: Path):
    from backend.runtime_version import IGNORED_PARTS

    for name in SERVICE_FILES:
        yield root / name
    for folder, extensions in ASSETS.items():
        base = root / folder
        if base.is_symlink() or not base.is_dir():
            raise ValueError(f"无效的源码目录 {folder}")
        for directory, children, filenames in os.walk(base, onerror=_raise_walk_error):
            children[:] = sorted(child for child in children if child not in IGNORED_PARTS
                                 and not child.startswith(".") and not (Path(directory) / child).is_symlink())
            for name in sorted(filenames):
                if name.startswith((".", "local_", "~$", "cookies", "storage-state")):
                    continue
                path = Path(directory, name)
                if path.suffix.lower() not in extensions or path.is_symlink():
                    continue
                if path.suffix.lower() == ".docx" and path.parent.name not in {
                    "archive_templates", "case_report_templates", "contract_assets"
                }:
                    continue
                yield path


def _raise_walk_error(exc):
    raise exc


def revision(root: Path, destination: Path | None = None) -> str:
    """Copy only allowed source files, preserving metadata but never sharing inodes."""
    digest = hashlib.sha256()
    frontend = hashlib.sha256()
    if (root / "scripts").is_symlink():
        raise ValueError("无效的脚本目录")
    for path in _files(root):
        metadata = path.lstat()
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError(f"无效的源文件 {path.name}")
        relative = path.relative_to(root)
        digest.update(f"{relative}\0{metadata.st_mtime_ns}:{metadata.st_size}\0".encode())
        if destination:
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as source, target.open("xb") as output:
                if relative.parts[0] == "frontend":
                    frontend.update(f"{relative}\0{metadata.st_size}\0".encode())
                    for block in iter(lambda: source.read(256 * 1024), b""):
                        frontend.update(block)
                        output.write(block)
                else:
                    shutil.copyfileobj(source, output)
            os.utime(target, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))
    if destination:
        (destination / "frontend-revision").write_text(frontend.hexdigest()[:16], encoding="ascii")
    return "r-" + digest.hexdigest()[:16]


def _mark(store, name, version):
    with tempfile.NamedTemporaryFile(dir=store, delete=False) as pending:
        pending.write(version.encode("ascii"))
    os.replace(pending.name, store / name)


def prepare(workspace: Path, expected: str) -> Path | None:
    """An edit during validation supersedes the entire candidate."""
    from scripts.private_smoke import verify_candidate

    store = workspace / STORE
    with tempfile.TemporaryDirectory(dir=store, prefix="pending-") as folder:
        candidate = Path(folder)
        if revision(workspace, candidate) != expected:
            return None
        verify_candidate(candidate)
        if revision(workspace) != expected or revision(candidate) != expected:
            return None
        target = store / expected
        if target.exists():
            if target.is_symlink() or revision(target) != expected:
                raise ValueError("本地运行副本已变化")
        else:
            candidate.rename(target)
        return target


class Workspace:
    def __init__(self, release: Path):
        self.root = release.parents[2]
        self.release = release
        self.store = release.parent
        self.next_release = None
        self.rejected = _marker(self.store, "attempt")
        self.status = "checking"
        self.stop = threading.Event()

    def ready(self):
        # A real startup can fail even after a clean-profile test. Commit the
        # pointer only after lifespan startup AND socket registration succeed.
        previous = _marker(self.store, "active")
        if previous != self.release.name:
            _mark(self.store, "active", self.release.name)
            (self.store / "attempt").unlink(missing_ok=True)
            self.rejected = ""
            LOG.info("已启用验证通过的本地版本 %s", self.release.name)
        for path in self.store.iterdir():
            if (REVISION.fullmatch(path.name) and path.name not in (previous, self.release.name)
                    and not path.is_symlink() and (path / "scripts/private_server.py").is_file()):
                try:
                    shutil.rmtree(path)
                except OSError:
                    LOG.warning("无法清理旧运行副本 %s", path.name, exc_info=True)

    def watch(self, server):
        pending = ""
        since = 0.0
        while not self.stop.is_set():
            try:
                current = revision(self.root)
                if current == self.release.name:
                    self.status = "current"
                    pending = ""
                elif current == self.rejected:
                    self.status = "rejected"
                    pending = ""
                elif current != pending:
                    self.status = "checking"
                    pending, since = current, time.monotonic()
                elif time.monotonic() - since >= SETTLE_SECONDS:
                    LOG.info("在临时目录检查本地改动 %s", current)
                    try:
                        candidate = prepare(self.root, current)
                    except (OSError, ValueError, RuntimeError):
                        self.status, self.rejected = "rejected", current
                        LOG.exception("新代码未通过启动检查，保留可用版本 %s", self.release.name)
                    else:
                        if candidate and self.request_switch(server, candidate):
                            return
                    pending = ""
            except (OSError, ValueError):
                if self.status != "rejected":
                    LOG.exception("工作区暂不可读，保留运行副本")
                self.status = "rejected"
                pending = ""
            self.stop.wait(1.5)

    def request_switch(self, server, candidate: Path):
        # Leave in-flight requests (including streamed answers) alone.
        while server.server_state.tasks:
            if self.stop.wait(1.5) or revision(self.root) != candidate.name:
                return False
        if self.stop.is_set() or revision(self.root) != candidate.name:
            return False
        _mark(self.store, "attempt", candidate.name)
        self.next_release = candidate
        server.should_exit = True
        return True


def _transition_timeout(phase):
    def recover():
        LOG.error("%s 超过 %s 秒，交由启动服务恢复已验证版本", phase, TRANSITION_SECONDS)
        os._exit(75)

    timer = threading.Timer(TRANSITION_SECONDS, recover)
    timer.daemon = True
    timer.start()
    return timer


def serve(workspace: Workspace, host: str, port: int):
    import uvicorn
    from backend.main import app

    app.state.private_workspace = workspace

    class PrivateServer(uvicorn.Server):
        async def startup(self, sockets=None):
            # Only bound a trial activation, after import and DB migrations.
            trial = workspace.rejected == workspace.release.name
            timer = _transition_timeout("新版本启动") if trial else None
            try:
                await super().startup(sockets=sockets)
            finally:
                if timer:
                    timer.cancel()
            if self.started:
                workspace.ready()
                threading.Thread(target=workspace.watch, args=(self,), name="stella-workspace", daemon=True).start()

    async def begin_cleanup():
        # Uvicorn drains requests before lifespan shutdown. Its graceful timeout
        # does not cover a stalled application shutdown hook.
        workspace.stop.set()
        if workspace.next_release:
            _transition_timeout("请求处理完毕后的后台清理")

    app.router.on_shutdown.insert(0, begin_cleanup)
    config = uvicorn.Config(app, host=host, port=port, access_log=False, log_config=None)
    server = PrivateServer(config)
    # Keep the listening socket across exec. Pending loopback connections queue
    # while the new interpreter starts. Never run two schedulers on one profile.
    listener = socket.socket(fileno=int(sys.argv[2])) if len(sys.argv) > 2 else config.bind_socket()
    listener.set_inheritable(False)
    with listener:
        server.run(sockets=[listener.dup()])
        if workspace.next_release:
            _execute(workspace.next_release, listener)
