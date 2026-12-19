"""LaunchAgent entry point that keeps macOS TCC attribution on Python.app."""

from __future__ import annotations

import os
import logging
import re
import signal
from logging.handlers import RotatingFileHandler
import subprocess
import sys
import threading
import time
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent.parent
STORE = ".private/verified-service"
REVISION = re.compile(r"r-[0-9a-f]{16}")
LOG_PART_BYTES = 5 * 1024 * 1024
SOURCE_CHANGE_SETTLE_SECONDS = 1.0


class _LoggerWriter:
    """Send print/traceback output through the bounded application logger."""

    def __init__(self, logger: logging.Logger, level: int) -> None:
        self.logger = logger
        self.level = level
        self._pending = ""

    def write(self, message: str) -> int:
        if not message:
            return 0
        self._pending += message
        while "\n" in self._pending:
            line, self._pending = self._pending.split("\n", 1)
            if line.strip():
                self.logger.log(self.level, line.rstrip())
        return len(message)

    def flush(self) -> None:
        if self._pending.strip():
            self.logger.log(self.level, self._pending.rstrip())
        self._pending = ""

    def isatty(self) -> bool:
        return False


def _trim_log_tail(path: Path, max_bytes: int) -> None:
    """Keep only the newest complete lines when an existing log is oversized."""
    if not path.exists() or path.stat().st_size <= max_bytes:
        return
    with path.open("rb") as source:
        source.seek(-max_bytes, os.SEEK_END)
        tail = source.read()
    newline = tail.find(b"\n")
    if newline >= 0:
        tail = tail[newline + 1:]
    with path.open("wb") as target:
        target.write(tail)


def configure_bounded_logging(runtime: Path) -> None:
    """Keep error/program logs while capping current + one backup at 10 MiB."""
    log_dir = runtime / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    server_log = log_dir / "private-server.log"
    _trim_log_tail(server_log, LOG_PART_BYTES)
    _trim_log_tail(Path(f"{server_log}.1"), LOG_PART_BYTES)

    handler = RotatingFileHandler(
        server_log,
        maxBytes=LOG_PART_BYTES,
        backupCount=1,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(logging.INFO)
    root_logger.addHandler(handler)
    logging.raiseExceptions = False

    # Third-party clients otherwise emit one INFO line for every successful
    # outbound request (for example Feishu synchronization). Keep only their
    # warnings/errors while preserving this application's own INFO messages.
    for noisy_logger in ("httpx", "httpcore", "urllib3"):
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)

    # launchd originally points fd 1/2 at the same unlimited file. Route all
    # Python output through the rotating handler and silence the raw fds so a
    # rollover cannot leave launchd writing into an archived inode.
    devnull_fd = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(devnull_fd, 1)
        os.dup2(devnull_fd, 2)
    finally:
        os.close(devnull_fd)
    sys.stdout = _LoggerWriter(logging.getLogger("legal_kb.stdout"), logging.INFO)
    sys.stderr = _LoggerWriter(logging.getLogger("legal_kb.stderr"), logging.ERROR)


def load_private_environment(project: Path = PROJECT_DIR) -> None:
    from backend.private_environment import private_environment_path

    env_path = private_environment_path(project)
    if not env_path.is_file():
        if env_path != project / ".env.private":
            raise FileNotFoundError(env_path)
        return
    # The installer writes shell-escaped values with printf %q. Ask bash only
    # to decode that file; the long-running process remains this Python.app.
    result = subprocess.run(
        [
            "/bin/bash",
            "-c",
            'set -a; . "$1"; env -0',
            "private-server-env",
            str(env_path),
        ],
        check=True,
        stdout=subprocess.PIPE,
    )
    for entry in result.stdout.split(b"\0"):
        if b"=" not in entry:
            continue
        key, value = entry.split(b"=", 1)
        os.environ[key.decode("utf-8")] = value.decode("utf-8")
    # 供应用内的登录用户管理安全地回写账号配置；不把文件位置暴露给浏览器。
    os.environ["LEGAL_KB_PRIVATE_ENV_PATH"] = str(env_path)


def _source_change_handler(baseline: str, restart_requested: threading.Event):
    """Restart the service automatically after a stable source change."""
    candidate = ""
    candidate_since = 0.0
    logger = logging.getLogger("legal_kb.source_watch")

    def observe(current: str) -> None:
        nonlocal candidate, candidate_since
        if current == baseline:
            candidate = ""
            return
        if current != candidate:
            candidate = current
            candidate_since = time.monotonic()
            return
        if restart_requested.is_set() or time.monotonic() - candidate_since < SOURCE_CHANGE_SETTLE_SECONDS:
            return
        logger.warning("检测到源码版本变化（%s -> %s），自动重启并重新加载最新代码", baseline, current)
        restart_requested.set()
        os.kill(os.getpid(), signal.SIGTERM)

    return observe


def _marker(store, name):
    try:
        value = (store / name).read_text(encoding="ascii").strip()
    except FileNotFoundError:
        return ""
    if not REVISION.fullmatch(value):
        raise ValueError("无效的本地服务版本标识")
    return value


def _execute(release: Path, listener=None):
    command = [sys.executable, "-B", str(release / "scripts/private_server.py"), "--verified-service"]
    if listener is not None:
        listener.set_inheritable(True)
        command.append(str(listener.fileno()))
    os.execv(sys.executable, command)


def launch_verified(workspace: Path):
    """Cold starts use the last successful startup, even during a broken edit."""
    store = workspace / STORE
    if store.parent.is_symlink() or store.is_symlink():
        raise ValueError("本地运行目录不能为链接")
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    if store.stat().st_uid != os.getuid() or store.stat().st_mode & 0o077:
        raise PermissionError("本地运行目录需仅限当前用户访问")
    active = _marker(store, "active")
    if active and not (store / active).is_symlink() and (store / active / "scripts/private_server.py").is_file():
        _execute(store / active)
        return
    # One-time initialization. Never open the live DB to validate a candidate.
    from scripts.private_reload import prepare, revision
    release = prepare(workspace, revision(workspace))
    if release is None:
        raise RuntimeError("首次启动检查期间源码发生变化，将重新检查")
    _execute(release)


def main() -> None:
    os.chdir(str(PROJECT_DIR))
    project_text = str(PROJECT_DIR)
    if project_text not in sys.path:
        sys.path.insert(0, project_text)
    workspace = None
    if os.environ.get("LEGAL_KB_PRIVATE_LAUNCHER"):
        # The source-connected Mac launcher owns a separate private profile.
        # Select the verified tree before Python caches any backend module.
        if sys.argv[1:2] != ["--verified-service"]:
            return launch_verified(PROJECT_DIR)
        from scripts import private_reload
        workspace = private_reload.Workspace(PROJECT_DIR)
        os.environ.setdefault("STELLA_MACOS_HELPERS_DIR", str(workspace.root / "dist/Stella.app/Contents/MacOS"))
    load_private_environment(workspace.root if workspace else PROJECT_DIR)
    if workspace and not os.environ.get("LEGAL_KB_RUNTIME_DIR"):
        raise RuntimeError("Verified service requires an external runtime directory")
    runtime = Path(os.environ.get("LEGAL_KB_RUNTIME_DIR", str(PROJECT_DIR))).expanduser().resolve()
    env_path = Path(os.environ.get("LEGAL_KB_PRIVATE_ENV_PATH", str(PROJECT_DIR / ".env.private")))
    if env_path != PROJECT_DIR / ".env.private" and runtime == PROJECT_DIR:
        raise RuntimeError("External private configuration requires a separate runtime directory")
    if runtime != PROJECT_DIR:
        database = Path(os.environ.get("LEGAL_KB_DB_PATH", str(runtime / "legal_kb.db")))
        if not database.is_file() or database.stat().st_size == 0:
            raise RuntimeError("Configured private runtime database is missing or empty")
    os.umask(0o077)
    os.environ.setdefault("LEGAL_KB_FDA_TARGET", os.path.realpath(sys.executable))
    os.environ.setdefault("LEGAL_KB_PRIVATE_MODE", "1")
    os.environ.setdefault("STELLA_WORKBUDDY_PRIVATE_AGENT", "1")
    os.environ.setdefault("LEGAL_KB_ALLOW_REMOTE_MANAGEMENT", "0")
    host = os.environ.get("LEGAL_KB_HOST", "").strip()
    if not host or host == "auto":
        # Private deployments expose this backend through Tailscale Serve,
        # which supplies HTTPS. Do not create a second plaintext LAN endpoint.
        host = "127.0.0.1"
    port = int(os.environ.get("PORT", "8000"))

    configure_bounded_logging(runtime)

    if workspace:
        return private_reload.serve(workspace, host, port)

    import uvicorn
    from backend.runtime_version import application_source_monitor

    monitor = application_source_monitor(PROJECT_DIR)
    restart_requested = threading.Event()
    monitor.start(on_sample=_source_change_handler(monitor.runtime_version, restart_requested))

    # Successful HTTP requests are intentionally omitted. Startup messages,
    # application warnings and errors continue to use the bounded log above.
    try:
        uvicorn.run(
            "backend.main:app",
            host=host,
            port=port,
            access_log=False,
            log_config=None,
        )
    finally:
        monitor.close()

    # Keep the guarantee even when this entrypoint is launched manually rather
    # than by launchd.  exec replaces the interpreter, so Python cannot reuse
    # cached modules from the old process.
    if restart_requested.is_set():
        entrypoint = os.environ.get("LEGAL_KB_PRIVATE_LAUNCHER", str(Path(__file__).resolve()))
        os.execv(sys.executable, [sys.executable, entrypoint, *sys.argv[1:]])


if __name__ == "__main__":
    main()
