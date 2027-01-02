"""Short-lived WorkBuddy handoffs. Only the original local grant can resume them."""
from __future__ import annotations

from decimal import Decimal
import hmac
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import tempfile
import time
import weakref

from .workbuddy_activity import _digest


LOG = logging.getLogger(__name__)
# Keep the immutable material manifest separate. A page read need only replace
# the small progress record, never re-encode a many-page PDF.
INPUTS = {"pages", "originals", "materials", "filing", "split_source", "pleading", "quoted_draft", "organizer"}
FOLDERS = ("local_inputs", "draft_temp", "folder_temp")
PLATFORM = sys.platform


def _protect(data, key, *, decrypt=False):
    if PLATFORM == "win32":
        from .windows_secrets import _crypt
        if not decrypt:
            return _crypt(key + data)
        raw = _crypt(data, decrypt=True)
        if not hmac.compare_digest(raw[:32], key):
            raise ValueError("授权已变化")
        return raw[32:]
    if PLATFORM != "darwin":
        raise OSError("当前平台不支持任务恢复")
    # macOS CommonCrypto one-shot AES-256-GCM. Authentication is checked by
    # the OS before the decoded data may be used.
    import ctypes as c
    library = c.CDLL("/usr/lib/system/libcommonCrypto.dylib")
    if decrypt:
        if len(data) < 28:
            raise ValueError("任务记录不完整")
        nonce, tag, data = data[:12], data[12:28], data[28:]
        operation = library.CCCryptorGCMOneshotDecrypt
    else:
        nonce, tag = secrets.token_bytes(12), c.create_string_buffer(16)
        operation = library.CCCryptorGCMOneshotEncrypt
    operation.argtypes = [c.c_uint32] + [c.c_void_p, c.c_size_t] * 4 + [c.c_void_p, c.c_void_p, c.c_size_t]
    output = c.create_string_buffer(len(data))
    if operation(0, key, len(key), nonce, 12, None, 0, data, len(data), output, tag, 16):
        raise ValueError("任务记录校验失败")
    return output.raw if decrypt else nonce + tag.raw + output.raw


def _encode(record):
    # JSON metadata followed by unique input bytes. A scan may have thousands
    # of pages referencing the same byte string. Never restore executable objects.
    blobs, indices = [], {}

    def encode(value):
        if isinstance(value, dict):
            if "@" in value or any(not isinstance(k, str) for k in value):
                return {"@": "map", "items": [[k, encode(v)] for k, v in value.items()]}
            return {k: encode(v) for k, v in value.items()}
        if isinstance(value, (set, tuple)):
            return {"@": type(value).__name__, "items": [encode(item) for item in value]}
        if isinstance(value, list):
            return [encode(v) for v in value]
        if isinstance(value, bytes):
            if id(value) not in indices:
                indices[id(value)] = len(blobs)
                blobs.append(value)
            return {"@": "bytes", "items": indices[id(value)]}
        if isinstance(value, Path):
            return {"@": "path", "items": str(value)}
        if isinstance(value, Decimal):
            # Pleading checks compare exact amounts against a set of sample fingerprints.
            return {"@": "decimal", "items": str(value)}
        return value

    header = json.dumps([encode(record), list(map(len, blobs))], ensure_ascii=False, separators=(",", ":")).encode()
    return b"".join([len(header).to_bytes(4, "big"), header, *blobs])


def _decode(data):
    def decode(value):
        if isinstance(value, list):
            return [decode(item) for item in value]
        if not isinstance(value, dict):
            return value
        if "@" not in value:
            return {k: decode(v) for k, v in value.items()}
        kind, items = value["@"], value["items"]
        if kind == "bytes":
            return blobs[items]
        if kind == "map":
            return {k: decode(v) for k, v in items}
        if kind == "path":
            return Path(items)
        if kind == "decimal":
            return Decimal(items)
        return {"tuple": tuple, "set": set}[kind](decode(v) for v in items)

    offset = 4 + int.from_bytes(data[:4], "big")
    record, sizes = json.loads(data[4:offset])
    blobs = []
    for size in sizes:
        blobs.append(data[offset:offset + size])
        offset += size
    return decode(record)


class _ResumedFolder:
    """Reattach only the exact temp directory, never a replacement or user path."""

    def __init__(self, name, identity):
        path = Path(name)
        self.identity = path.lstat()
        if (path.parent != Path(tempfile.gettempdir()).resolve() or path.resolve() != path
                or not path.name.startswith(("stella-workbuddy-", "stella-pleadings-"))
                or not path.is_dir() or (self.identity.st_dev, self.identity.st_ino) != identity):
            raise ValueError("临时目录已变化")
        self.name = name
        # Match TemporaryDirectory when the last owner releases a draft after
        # a successful manual save, and disconnect this cleanup on handover.
        self._finalizer = weakref.finalize(self, self._remove, name, self.identity)

    @staticmethod
    def _remove(name, identity):
        try:
            if os.path.samestat(identity, os.lstat(name)):
                shutil.rmtree(name)
        except FileNotFoundError:
            pass
        except OSError:
            LOG.warning("恢复的临时目录仍被占用，清理未完成。")

    def cleanup(self):
        self._finalizer()


class Recovery:
    def __init__(self, directory, write):
        self.root = directory / "temporary"
        self.write = write
        self.loaded = False
        self.registered = {}

    def key(self, token, path):
        user = os.getuid() if hasattr(os, "getuid") else "DPAPI"
        context = f"stella/wb/v1/{user}/{path.resolve()}"
        return hmac.digest(token.encode(), context.encode(), "sha256")

    def _cleanup_key(self, path, *, create=False):
        # Only the disposable directory identities need to survive grant loss.
        # Bind their authenticated record to this installation and this exact task.
        seed = self.root.parent / ".cleanup-key"
        if create and not seed.exists():
            try:
                fd = os.open(seed, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "wb") as out:
                    out.write(secrets.token_bytes(32))
        if seed.is_symlink() or not seed.is_file() or seed.stat().st_size != 32:
            raise ValueError("临时目录清理凭据不可用")
        return self.key(seed.read_bytes().hex() + "/" + path.name, self.root)

    def _register(self, path, data):
        folders = [data[field] for field in FOLDERS if field in data]
        if folders:
            if self.registered.get(path) != folders or not path.exists():
                self.write(path, _protect(_encode(folders), self._cleanup_key(path, create=True)))
                self.registered[path] = folders
        elif self.registered.pop(path, None) or path.exists():
            path.unlink(missing_ok=True)

    def _cleanup_orphan(self, receipt):
        # Never infer ownership from a temporary directory name or an unverified path.
        if receipt.is_symlink() or not receipt.is_file() or receipt.stat().st_size > 16384:
            return
        try:
            raw = _protect(receipt.read_bytes(), self._cleanup_key(receipt), decrypt=True)
            for name, identity in _decode(raw):
                try:
                    _ResumedFolder(name, identity).cleanup()
                except FileNotFoundError:
                    pass  # Already removed by normal expiry.
        except (OSError, ValueError, TypeError, KeyError, IndexError):
            LOG.warning("无法核实临时目录的归属，已保留目录。")

    def discard(self, key):
        if self.root.is_symlink():
            return
        stem = _digest(key)
        self.registered.pop(self.root / (stem + ".folders"), None)
        for suffix in (".task", ".inputs", ".folders"):
            try:
                (self.root / (stem + suffix)).unlink(missing_ok=True)
            except OSError:
                LOG.warning("未能清理 WorkBuddy 临时记录。")

    def save(self, task, *, writing=False):
        from dataclasses import asdict
        key, token = task["id"], task["token"]
        if task["state"] == "cancelled":
            self.discard(key)
            return
        try:
            if self.root.is_symlink():
                raise OSError("暂存目录已变化")
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            path = self.root / (_digest(key) + ".task")
            inputs = path.with_suffix(".inputs")
            data = {k: v for k, v in task.items()
                    if k not in INPUTS and k not in FOLDERS and k not in ("token", "recovery_error")}
            data["writing"] = writing or task["writing"]
            if task["state"] in ("waiting", "reading") and not inputs.exists():
                fields = {k: task[k] for k in INPUTS if k in task}
                for k in ("materials", "split_source"):
                    if k in fields:
                        fields[k] = asdict(fields[k])
                self.write(inputs, _protect(_encode(fields), self.key(token, inputs)))
            for field in FOLDERS:
                if work := task.get(field):
                    folder = Path(work.name)
                    if folder.is_symlink():
                        raise ValueError("临时目录已变化")
                    folder = folder.resolve()
                    if not hasattr(work, "identity"):
                        work.identity = folder.lstat()
                    meta = work.identity
                    data[field] = (str(folder), (meta.st_dev, meta.st_ino))
            self._register(path.with_suffix(".folders"), data)
            self.write(path, _protect(_encode(data), self.key(token, path)))
            if task["state"] not in ("waiting", "reading"):
                inputs.unlink(missing_ok=True)
            task.pop("recovery_error", None)
        except (OSError, ValueError, TypeError, AttributeError, RecursionError) as exc:
            self.discard(key)
            task["recovery_error"] = True
            LOG.warning("WorkBuddy 任务仅在本次运行中有效，未能加密暂存（%s）。", type(exc).__name__)

    def load(self, settings, lifetime):
        self.loaded = True
        self.registered.clear()
        if not self.root.is_dir() or self.root.is_symlink():
            return {}
        token = settings.get("token")
        records = []
        for path in self.root.glob("*.task"):
            if not re.fullmatch("[a-f0-9]{64}", path.stem):
                continue
            inputs = path.with_suffix(".inputs")
            folders = []
            try:
                if not token or path.is_symlink() or inputs.is_symlink():
                    raise ValueError("连接已撤销")
                task = _decode(_protect(path.read_bytes(), self.key(token, path), decrypt=True))
                if path.stem != _digest(task["id"]):
                    raise ValueError("记录已变化")
                task.update(token=token, pages=[], originals={}, filing=None)
                for field in FOLDERS:
                    if field in task:
                        task[field] = _ResumedFolder(*task[field])
                        folders.append(task[field])
                remaining = task["deadline"] - time.time()
                if (task["writing"] or not 0 < remaining <= lifetime or task["expires"] <= time.monotonic()
                        or task.get("_owner", "") != settings.get("account", "")
                        or any(not settings.get("permissions", {}).get(k) for k in task["scopes"])):
                    raise ValueError("写入中断或授权已到期")
                task["expires"] = min(task["expires"], time.monotonic() + remaining)
                if task["state"] in ("waiting", "reading"):
                    fields = _decode(_protect(inputs.read_bytes(), self.key(token, inputs), decrypt=True))
                    if scope := fields.get("materials"):
                        from .case_folder_materials import Entry
                        from .task_case_scope import Scope
                        scope["entries"] = {i: Entry(**row) for i, row in scope["entries"].items()}
                        fields["materials"] = Scope(**scope)
                    if source := fields.get("split_source"):
                        from .task_pdf_split import Source
                        fields["split_source"] = Source(**source)
                    task.update(fields)
                else:
                    inputs.unlink(missing_ok=True)
                records.append(task)
            except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError, RecursionError) as exc:
                LOG.info("WorkBuddy 临时任务已失效或内容不可用（%s）。", type(exc).__name__)
                try:
                    path.unlink(missing_ok=True)
                    for folder in folders:
                        folder.cleanup()
                except OSError:
                    LOG.warning("未能清理失效的 WorkBuddy 临时任务。")
        for entry in self.root.iterdir():
            if (entry.suffix in (".inputs", ".folders") and re.fullmatch("[a-f0-9]{64}", entry.stem)
                    and not entry.with_suffix(".task").exists()):
                try:
                    if entry.suffix == ".folders":
                        self._cleanup_orphan(entry)
                    entry.unlink(missing_ok=True)
                except OSError:
                    LOG.warning("未能清理已失效的 WorkBuddy 暂存材料。")
        return {task["id"]: task for task in sorted(records, key=lambda t: t["deadline"])}

    @staticmethod
    def handover(task):
        # CPython TemporaryDirectory normally deletes the workspace on exit.
        # Retain it only for a recoverable task; expiry/revocation owns cleanup.
        for field in FOLDERS:
            work = task.get(field)
            if work and isinstance(work, (tempfile.TemporaryDirectory, _ResumedFolder)):
                work._finalizer.detach()
