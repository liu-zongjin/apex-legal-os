"""Journalled file operations for a confirmed local case-folder plan."""

from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException

from . import case_folder_native as native
from .case_automation import (
    CASE_FOLDER_NAMES,
    LEGACY_COURT_DOCUMENT_SUBDIRS,
    _applied_folder_names,
    _folder_identity_from_db,
    _folder_name_key,
    _rewrite_managed_paths,
    case_folder_lock,
)

path_key = _folder_name_key
_RESERVED = re.compile(r"^(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[1-9¹²³])(?: *\.|$)", re.I)
_INVALID = re.compile(r'[<>:"\\|?*\x00-\x1f\x7f\ud800-\udfff]')
_PENDING = {"pending", "staging", "ready", "undoing"}
CLEANUP_VERSION = 2


def valid_relative(value: str) -> bool:
    """A literal, portable POSIX path. Never trim or repair an approved path."""
    if not isinstance(value, str) or not value or _INVALID.search(value):
        return False
    return all(
        part
        and not part.startswith((".", "~$"))
        and not part.endswith(".")
        and part == part.strip()
        and not _RESERVED.match(part)
        and not part.casefold().endswith((".lnk", ".url", ".webloc", ".alias"))
        and len(part.encode("utf-8")) <= 255
        for part in value.split("/")
    )


def ensure_schema(conn):
    # Separate intents from the system-folder rename journal. The latter's
    # startup reconciliation must never act on an uncompleted organizer batch.
    conn.execute("""CREATE TABLE IF NOT EXISTS folder_organizer_batches (
        case_id INTEGER NOT NULL REFERENCES case_manager_cases(id) ON DELETE CASCADE,
        batch_id TEXT NOT NULL, root TEXT NOT NULL, root_id TEXT NOT NULL,
        copy_root TEXT NOT NULL, copy_id TEXT NOT NULL, bound_at TEXT NOT NULL, parents TEXT NOT NULL,
        undo_requested INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(case_id,batch_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS folder_organizer_operations (
        case_id INTEGER NOT NULL, batch_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
        id TEXT NOT NULL, src TEXT NOT NULL, dst TEXT NOT NULL, version TEXT NOT NULL,
        status TEXT NOT NULL, error TEXT NOT NULL DEFAULT '', sha256 TEXT NOT NULL DEFAULT '',
        output_version TEXT NOT NULL DEFAULT '', stage TEXT NOT NULL DEFAULT '',
        created_dirs TEXT NOT NULL DEFAULT '[]',
        PRIMARY KEY(case_id,batch_id,ordinal),
        FOREIGN KEY(case_id,batch_id) REFERENCES folder_organizer_batches(case_id,batch_id) ON DELETE CASCADE)""")


class _Conflict(Exception):
    pass


class _Stopped(Exception):
    pass


def _identity(info):
    return [str(info.st_dev), str(info.st_ino)]


def _version(info):
    return [*_identity(info), info.st_size, info.st_mtime_ns]


def _linked(info):
    # Windows junctions, mount points and cloud placeholders can also redirect.
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def _directory(info):
    if _linked(info) or not stat.S_ISDIR(info.st_mode) or not info.st_ino:
        raise _Conflict("目录不可用，或包含链接、重解析点")


def _root_id(path):
    info = path.lstat()
    _directory(info)
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise _Conflict("目录不是已核验的真实路径")
    return _identity(info)


def _overlap(first, second):
    left, right = [tuple(map(path_key, path.parts)) for path in (first, second)]
    return left[: len(right)] == right or right[: len(left)] == left


def _roots(conn, case_id, root, copy_root, batch=None):
    try:
        source_id = _root_id(root)
        copy_id = _root_id(copy_root) if copy_root else []
    except (OSError, _Conflict, RuntimeError) as exc:
        raise HTTPException(409, "案件或副本目录目前不可用，请核对目录") from exc
    if batch and (
        str(root) != batch["root"]
        or source_id != json.loads(batch["root_id"])
        or copy_id != json.loads(batch["copy_id"])
    ):
        raise HTTPException(409, "批次对应的目录已更换，请核对后再操作")
    current = conn.execute(
        """SELECT real_path,device_id,inode,updated_at,native_locator
        FROM case_manager_folder_bindings WHERE case_id=?""",
        (case_id,),
    ).fetchone()
    if (
        not current
        or current["real_path"] != str(root)
        or str(_folder_identity_from_db(current["inode"])) != source_id[1]
        or (batch and batch["bound_at"] != current["updated_at"])
    ):
        raise HTTPException(409, "案件文件夹绑定已变化，请重新扫描")
    if str(_folder_identity_from_db(current["device_id"])) != source_id[0]:
        if not current["native_locator"] or not native.matches(current["native_locator"], root, root.stat()):
            raise HTTPException(409, "案件文件夹所在的卷已更换，请核对绑定")
    for owner, path, device, inode in conn.execute(
        "SELECT case_id,real_path,device_id,inode FROM case_manager_folder_bindings"
    ):
        identity = [str(_folder_identity_from_db(x)) for x in (device, inode)]
        if owner != case_id and (identity == source_id or _overlap(root, Path(path))):
            raise HTTPException(409, "本目录与其他案件共用或嵌套，不能整理")
        if copy_root and (identity == copy_id or _overlap(copy_root, Path(path))):
            raise HTTPException(409, "副本目录与案件目录重叠，请另选目录")
    return source_id, copy_id, current["updated_at"]


class _File:
    """Parent descriptor anchors operations on POSIX. Windows checks reparse points."""

    def __init__(self, path, fd):
        self.path, self.fd = path, fd
        self.name = path.name if fd is not None else path
        self.parent_id = _identity(os.fstat(fd) if fd is not None else path.parent.lstat())

    def verify_parent(self):
        parent = self.path.parent
        current = parent.lstat()
        _directory(current)
        try:
            if self.parent_id != _identity(current) or parent.resolve(strict=True) != parent:
                raise _Conflict("操作期间上级目录已被替换")
        except RuntimeError as exc:
            raise _Conflict("上级目录包含循环链接") from exc

    def info(self):
        return os.stat(self.name, dir_fd=self.fd, follow_symlinks=False)

    def exists(self):
        try:
            self.info()
            return True
        except FileNotFoundError:
            return False

    def require_free(self):
        key = path_key(self.path.name)
        if self.exists() or any(
            path_key(name) == key for name in os.listdir(self.fd if self.fd is not None else self.path.parent)
        ):
            raise _Conflict("目标已存在同名文件或目录，未覆盖")

    def check(self, version):
        info = self.info()
        if _linked(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise _Conflict("仅可整理独立普通文件，已跳过链接或特殊文件")
        if not info.st_ino or _version(info) != version:
            raise _Conflict("文件身份或版本已变化，未处理")

    def read(self, version):
        self.check(version)
        fd = os.open(
            self.name,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0),
            dir_fd=self.fd,
        )
        file = os.fdopen(fd, "rb")
        if _version(os.fstat(fd)) != version:
            file.close()
            raise _Conflict("读取时文件已被替换")
        return file

    def digest(self, version, *, output=None, should_stop=None):
        digest = hashlib.sha256()
        with self.read(version) as file:
            remaining = version[2]
            while remaining:
                if should_stop and should_stop():
                    raise _Stopped
                block = file.read(min(remaining, 1024 * 1024))
                if not block:
                    break
                remaining -= len(block)
                digest.update(block)
                if output:
                    output.write(block)
            if remaining or file.read(1) or _version(os.fstat(file.fileno())) != version:
                raise _Conflict("读取期间文件已变化")
        self.check(version)
        return digest.hexdigest()

    def unlink(self):
        os.unlink(self.name, dir_fd=self.fd)


@contextmanager
def _file(root, root_id, relative, *, create=None, parents=None, restore=None):
    if not valid_relative(relative):
        raise _Conflict("文件路径无效或含不可移植的名称")
    path = root
    fd = None
    try:
        for index, part in enumerate([None, *relative.split("/")[:-1]]):
            if part is not None:
                path /= part
            name = part if fd is not None else path
            tracked = index and parents is not None
            if tracked and str(path) not in parents:
                raise _Conflict("超出预览确认的父目录范围")
            # A reused path is never an undo target, even if its inode was recycled.
            if tracked and restore and str(path) in parents.get(":removed", {}):
                folder = _File(path, fd)
                folder.verify_parent()
                folder.require_free()
                os.mkdir(name, mode=parents[":removed"][str(path)], dir_fd=fd)
                restored = folder.info()
                _directory(restored)
                previous = parents[str(path)]
                parents[str(path)] = _identity(restored)
                del parents[":removed"][str(path)]
                restore(str(path), previous)
            try:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                if create is None or not index:
                    raise
                if tracked and parents[str(path)] is not None:
                    raise _Conflict("确认时已有的目录已被移除")
                # Reject aliases even on a case-sensitive filesystem.
                _File(path, fd).require_free()
                os.mkdir(name, mode=0o700, dir_fd=fd)
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                create.append([path.relative_to(root).as_posix(), _identity(info)])
                if tracked:
                    parents[str(path)] = _identity(info)
            _directory(info)
            if tracked and parents[str(path)] != _identity(info):
                raise _Conflict("确认后上级目录已被替换或新建，未处理")
            if (not index and _identity(info) != root_id) or str(info.st_dev) != root_id[0]:
                raise _Conflict("目录已被替换或跨越挂载点")
            if os.name != "nt":
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                if fd is not None:
                    os.close(fd)
                fd = child
                if not os.path.samestat(info, os.fstat(fd)):
                    raise _Conflict("目录在操作中被替换")
        yield _File(root / relative, fd)
    finally:
        if fd is not None:
            os.close(fd)


def _rename(source, target):
    """Use the kernel's no-replace operation, including after a racing create."""
    if os.name == "nt":
        os.rename(source.path, target.path)  # Windows MoveFileEx without REPLACE_EXISTING.
        return
    library = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        function, flag = library.renameatx_np, 0x4  # RENAME_EXCL
    else:
        function, flag = library.renameat2, 1  # RENAME_NOREPLACE
    function.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    if function(source.fd, os.fsencode(source.name), target.fd, os.fsencode(target.name), flag):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def _batch(conn, case_id, batch_id):
    row = conn.execute(
        "SELECT * FROM folder_organizer_batches WHERE case_id=? AND batch_id=?", (case_id, batch_id)
    ).fetchone()
    return dict(row) if row else None


def _rows(conn, case_id, batch_id):
    return [
        dict(row)
        for row in conn.execute(
            "SELECT * FROM folder_organizer_operations WHERE case_id=? AND batch_id=? ORDER BY ordinal",
            (case_id, batch_id),
        )
    ]


def status(get_db, case_id, batch_id):
    with get_db() as conn:
        batch = _batch(conn, case_id, batch_id)
        if batch is None:
            return None
        rows = _rows(conn, case_id, batch_id)
    undoing = bool(batch["undo_requested"])
    items = []
    interrupted = False
    for row in rows:
        item = {key: row[key] for key in ("id", "src", "dst", "status")}
        item["version"] = json.loads(row["version"])
        item["output_version"] = json.loads(row["output_version"]) if row["output_version"] else []
        if row["error"]:
            item["error"] = row["error"]
        if row["status"] in _PENDING or (undoing and not row["error"] and row["status"] in ("moved", "copied")):
            interrupted = True
            item["status"] = "pending"
        items.append(item)
    if interrupted:
        state = "interrupted"
    elif undoing:
        state = "partial" if any(row["status"] in ("moved", "copied") for row in rows) else "undone"
    elif any(row["status"] in ("failed", "skipped") for row in rows):
        state = "partial"
    else:
        state = "complete"
    report = {"batch_id": batch_id, "status": state, "items": items, "undo_requested": undoing}
    parents = json.loads(batch["parents"])
    if parents and ":removed" in parents:
        report["cleaned"] = len(parents[":removed"])
        report["cleanup_version"] = parents.get(":cleanup_version", 1)
    return report


def _save(conn, row, state, error=""):
    row.update(status=state, error=error)
    conn.execute(
        """UPDATE folder_organizer_operations SET status=:status,error=:error,
        sha256=:sha256,output_version=:output_version,stage=:stage,created_dirs=:created_dirs
        WHERE case_id=:case_id AND batch_id=:batch_id AND ordinal=:ordinal""",
        row,
    )


def _check_digest(file, version, digest, should_stop=None):
    if file.digest(version, should_stop=should_stop) != digest:
        raise _Conflict("文件内容已变化，已保留现状")


def _stage_file(target, row):
    if not re.fullmatch(r"\.stella-[a-f0-9]{32}\.tmp", row["stage"]):
        raise _Conflict("副本暂存记录无效")
    return _File(target.path.with_name(row["stage"]), target.fd)


def _discard_stage(row, source, target):
    """Only remove an owned temporary file, never another file in its place."""
    stage = _stage_file(target, row)
    if not stage.exists():
        return
    version = _version(stage.info())
    if version[:2] != json.loads(row["output_version"])[:2]:
        raise _Conflict("副本暂存文件已被替换，已保留")
    if row["status"] == "ready":
        _check_digest(stage, json.loads(row["output_version"]), row["sha256"])
    else:
        # A process crash mid-copy can leave a prefix, with no complete digest.
        with stage.read(version) as partial, source.read(json.loads(row["version"])) as original:
            for block in iter(lambda: partial.read(1024 * 1024), b""):
                if original.read(len(block)) != block:
                    raise _Conflict("未完成的副本暂存文件已变化，已保留")
    stage.check(version)
    stage.unlink()


def _prepare(conn, row, source, target, copy, should_stop):
    version = json.loads(row["version"])
    target.require_free()
    if copy:
        row["stage"] = f".stella-{uuid.uuid4().hex}.tmp"
        stage = _stage_file(target, row)
        fd = os.open(
            stage.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600, dir_fd=stage.fd
        )
        with os.fdopen(fd, "wb") as output:
            row["output_version"] = json.dumps(_version(os.fstat(fd)))
            _save(conn, row, "staging")
            conn.commit()
            digest = source.digest(version, output=output, should_stop=should_stop)
            output.flush()
            os.fsync(fd)
        result = _version(stage.info())
        if result[:2] != json.loads(row["output_version"])[:2]:
            raise _Conflict("暂存文件已被替换，停止复制")
        _check_digest(stage, result, digest, should_stop)
    else:
        digest = source.digest(version, should_stop=should_stop)
        result = version
    row.update(sha256=digest, output_version=json.dumps(result))
    _save(conn, row, "ready")
    conn.commit()


def _record_move(conn, row, root, source, target, version):
    # Do the constraint checks BEFORE the filesystem operation. In particular
    # a stale destination index must not become the new file's source record.
    case_id = row["case_id"]
    relative = target.path.relative_to(root)
    tables = {item[0] for item in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table in ("case_manager_local_file_index", "case_manager_files", "case_archive_materials"):
        if (
            table in tables
            and conn.execute(
                f"SELECT 1 FROM {table} WHERE case_id=? AND relative_path IN (?,?)",
                (case_id, relative.as_posix(), str(relative)),
            ).fetchone()
        ):
            raise _Conflict("目标路径仍有案件文件记录，已保留原引用")
    _rewrite_managed_paths(conn, source.path, target.path, [(case_id, str(root))])
    conn.execute(
        """INSERT INTO case_manager_folder_path_changes
        (root_path,old_path,new_path,source_inode,completed_at) VALUES (?,?,?,?,?)""",
        (str(root), str(source.path), str(target.path), version[1], time.time()),
    )


def _publish(conn, batch, row, root, copy_root, source, target, *, reverse=False, recovered=False):
    """Commit references, history and result together. An interrupted commit
    leaves only the durable ready/undoing intent for explicit reconciliation."""
    version = json.loads(row["output_version"])
    conn.execute("BEGIN IMMEDIATE")
    _roots(conn, row["case_id"], root, copy_root, batch)
    source.verify_parent()
    target.verify_parent()
    if not copy_root:
        _record_move(conn, row, root, source, target, version)
    _save(conn, row, "undone" if reverse else "copied" if copy_root else "moved")
    if not recovered:
        if reverse and copy_root:
            source.check(json.loads(row["version"]))
            target.check(version)
            target.unlink()
        else:
            current = _stage_file(target, row) if copy_root else source
            target.require_free()
            current.check(version)
            if copy_root:
                source.check(json.loads(row["version"]))
            _rename(current, target)
    conn.commit()


def _forward(conn, batch, row, root, copy_root, source, target, should_stop):
    copy = copy_root is not None
    if row["status"] == "staging":
        _discard_stage(row, source, target)
        _save(conn, row, "pending")
        conn.commit()
    if row["status"] == "ready":
        # A crash after the atomic rename but before SQL commit: trust only the
        # recorded destination identity and digest, never a matching name.
        previous = _stage_file(target, row) if copy else source
        if not previous.exists():
            _check_digest(target, json.loads(row["output_version"]), row["sha256"], should_stop)
            _publish(conn, batch, row, root, copy_root, source, target, recovered=True)
            return
        _check_digest(previous, json.loads(row["output_version"]), row["sha256"], should_stop)
        if copy:
            _check_digest(source, json.loads(row["version"]), row["sha256"], should_stop)
    if batch["undo_requested"]:
        if copy and row["status"] == "ready":
            _discard_stage(row, source, target)
        _save(conn, row, "skipped", "批次已撤销，未执行此项")
        conn.commit()
        return
    if row["status"] == "pending":
        _prepare(conn, row, source, target, copy, should_stop)
    _publish(conn, batch, row, root, copy_root, source, target)


def _reverse(conn, batch, row, root, copy_root, source, target, should_stop):
    version = json.loads(row["output_version"])
    if row["status"] == "undoing" and not target.exists():
        if not copy_root:
            _check_digest(source, version, row["sha256"], should_stop)
        _publish(conn, batch, row, root, copy_root, target, source, reverse=True, recovered=True)
        return
    _check_digest(target, version, row["sha256"], should_stop)
    if copy_root:
        # Do not remove the last surviving copy when the original is gone.
        _check_digest(source, json.loads(row["version"]), row["sha256"], should_stop)
    else:
        source.require_free()
    _save(conn, row, "undoing")
    conn.commit()
    if copy_root:
        _publish(conn, batch, row, root, copy_root, source, target, reverse=True)
    else:
        _publish(conn, batch, row, root, copy_root, target, source, reverse=True)


def _message(exc):
    if isinstance(exc, _Conflict):
        return str(exc)
    if isinstance(exc, sqlite3.IntegrityError):
        return "案件引用记录冲突，未改写已有记录"
    if isinstance(exc, FileNotFoundError):
        return "原文件或目录已移动，请核对"
    if isinstance(exc, FileExistsError):
        return "目标已存在，未覆盖"
    if isinstance(exc, PermissionError):
        return "权限不足或文件正被占用，请检查后重试"
    if exc.errno == errno.ENOSPC:
        return "磁盘剩余空间不足"
    if exc.errno == errno.EXDEV:
        return "无法跨卷移动，请使用独立副本"
    return f"文件操作失败，系统错误 {exc.errno}"


def _process(conn, batch, row, root, copy_root, should_stop):
    undo = bool(batch["undo_requested"])
    source_id = json.loads(batch["root_id"])
    target_id = json.loads(batch["copy_id"]) if copy_root else source_id
    if undo and row["status"] == "pending":
        _save(conn, row, "skipped", "批次已撤销，未执行此项")
        return
    created = []
    try:
        restore = None
        if undo and not copy_root and row["status"] in ("moved", "undoing"):
            restore = lambda key, old: _restored_parent(conn, batch, key, old)
        with _file(root, source_id, row["src"], parents=batch["parents"], restore=restore) as source:
            if row["status"] == "pending":
                source.check(json.loads(row["version"]))
            with _file(
                copy_root or root,
                target_id,
                row["dst"],
                create=created if row["status"] == "pending" else None,
                parents=batch["parents"],
            ) as target:
                if created:
                    row["created_dirs"] = json.dumps(created)
                    _save(conn, row, "pending")
                    conn.commit()
                if row["status"] in ("pending", "staging", "ready"):
                    _forward(conn, batch, row, root, copy_root, source, target, should_stop)
                if undo and row["status"] in ("moved", "copied", "undoing"):
                    _reverse(conn, batch, row, root, copy_root, source, target, should_stop)
    except (_Conflict, OSError, sqlite3.IntegrityError, _Stopped) as exc:
        conn.rollback()
        current = dict(
            conn.execute(
                """SELECT * FROM folder_organizer_operations
            WHERE case_id=:case_id AND batch_id=:batch_id AND ordinal=:ordinal""",
                row,
            ).fetchone()
        )
        if created:
            current["created_dirs"] = json.dumps(created)
        if isinstance(exc, _Stopped) and current["status"] != "staging":
            if created:
                _save(conn, current, current["status"])
                conn.commit()
            raise
        if copy_root and current["status"] in ("staging", "ready"):
            try:
                with _file(root, source_id, row["src"]) as src, _file(copy_root, target_id, row["dst"]) as dst:
                    _discard_stage(current, src, dst)
            except (_Conflict, OSError) as cleanup:
                exc = cleanup
        if isinstance(exc, _Stopped):
            if current["status"] == "staging":
                _save(conn, current, "pending")
            conn.commit()
            raise
        state = "failed"
        if current["status"] in ("copied", "moved", "undoing"):
            state = "copied" if copy_root else "moved"
        _save(conn, current, state, _message(exc))


def _save_parents(conn, batch):
    conn.execute(
        "UPDATE folder_organizer_batches SET parents=? WHERE case_id=? AND batch_id=?",
        (json.dumps(batch["parents"], ensure_ascii=False), batch["case_id"], batch["batch_id"]),
    )
    conn.commit()


def _restored_parent(conn, batch, key, old):
    """Only a mkdir by our undo can transfer an earlier journal's exact identity."""
    parents = batch["parents"]
    new = parents[key]
    relative = Path(key).relative_to(batch["root"]).as_posix()
    for previous in parents.get(":shared", {}).pop(key, []):
        prior = _batch(conn, batch["case_id"], previous)
        if not prior or any(prior[k] != batch[k] for k in ("root", "root_id", "bound_at", "copy_root")):
            continue
        mapping = json.loads(prior["parents"]) or {}
        if mapping.get(key) == old and key not in mapping.get(":removed", {}):
            mapping[key] = new
            conn.execute(
                "UPDATE folder_organizer_batches SET parents=? WHERE case_id=? AND batch_id=?",
                (json.dumps(mapping, ensure_ascii=False), batch["case_id"], previous),
            )
        for row in conn.execute(
            "SELECT ordinal,created_dirs FROM folder_organizer_operations "
            "WHERE case_id=? AND batch_id=? AND created_dirs<>'[]'",
            (batch["case_id"], previous),
        ):
            created = json.loads(row["created_dirs"])
            if [relative, old] in created:
                created[created.index([relative, old])] = [relative, new]
                conn.execute(
                    "UPDATE folder_organizer_operations SET created_dirs=? WHERE case_id=? AND batch_id=? AND ordinal=?",
                    (json.dumps(created), batch["case_id"], previous, row["ordinal"]),
                )
    _save_parents(conn, batch)


def check_undo_order(conn, case_id, batch_id):
    for row in conn.execute(
        "SELECT parents FROM folder_organizer_batches WHERE case_id=? AND batch_id<>? AND parents LIKE '%:shared%'",
        (case_id, batch_id),
    ):
        parents = json.loads(row[0])
        if any(batch_id in tied and (key in parents.get(":removed", {}) or key == parents.get(":removing", [None])[0])
               for key, tied in parents.get(":shared", {}).items()):
            raise HTTPException(409, "较新的整理清理了本批次使用的目录，请先撤销较新的整理")


def protected_directories(names):
    protected = {path_key(n) for n in (*names.values(), *LEGACY_COURT_DOCUMENT_SUBDIRS)}
    protected.update(path_key(v[0]) for v in CASE_FOLDER_NAMES.values())
    return protected


def _empty_source(folder, identity):
    """Empty, or only an ordinary macOS Finder layout cache. Never follow a child link."""
    folder.verify_parent()
    info = folder.info()
    _directory(info)
    if _identity(info) != identity:
        raise _Conflict("原目录已更换")
    if getattr(info, "st_file_attributes", 0) & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM):
        return False
    if sys.platform == "darwin":
        fd = os.open(folder.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder.fd)
        try:
            if not os.path.samestat(info, os.fstat(fd)):
                raise _Conflict("原目录已更换")
            entries = os.listdir(fd)
            if entries and entries != [".DS_Store"]:
                return False
            from .case_files import _finder_tags_for_path

            if _finder_tags_for_path(folder.path):
                return False
            if entries:
                cache = _File(folder.path / ".DS_Store", fd)
                version = _version(cache.info())
                with cache.read(version) as stream:
                    if stream.read(8) != b"\x00\x00\x00\x01Bud1":
                        return False
                cache.verify_parent()
                cache.check(version)
                cache.unlink()
        finally:
            os.close(fd)
    return True


def cleanup(get_db, case_id, batch_id, root):
    """Only prune verified original ancestors of a finished in-place move."""
    with case_folder_lock, get_db() as conn:
        batch = _batch(conn, case_id, batch_id)
        if not batch or batch["copy_root"] or batch["undo_requested"]:
            raise HTTPException(409, "仅可清理已完成的原地整理记录")
        root_id, _, _ = _roots(conn, case_id, root, None, batch)
        rows = _rows(conn, case_id, batch_id)
        parents = batch["parents"] = json.loads(batch["parents"])
        if not parents or not rows or any(r["status"] != "moved" for r in rows):
            return
        # The journal's other keys are absolute paths. A non-path key also
        # distinguishes an already checked batch from a pre-cleanup record.
        if parents.get(":cleanup_version") == CLEANUP_VERSION and ":removing" not in parents:
            return
        removed = parents.setdefault(":removed", {})
        if ":removing" in parents:
            key, mode = parents.pop(":removing")
            if not os.path.lexists(key):
                removed[key] = mode
        binding = conn.execute(
            "SELECT subdirs_json FROM case_manager_folder_bindings WHERE case_id=?", (case_id,)
        ).fetchone()
        names = _applied_folder_names(binding[0])
        protected = protected_directories(names)
        candidates = set()
        for row in rows:
            source = Path(row["src"])
            if not valid_relative(row["src"]) or path_key(source.parts[0]) in protected:
                continue
            candidates.update(p.as_posix() for p in source.parents if p.parts)
        # Record the specific prior batches sharing a source or destination.
        # Undo must recreate it before those batches can be reversed.
        shared = {}
        for other, src, dst, status, compatible in conn.execute(
            "SELECT batch_id,src,dst,status,(b.root=? AND b.root_id=? AND b.bound_at=? AND b.undo_requested=0 "
            "AND b.copy_root='' AND b.parents<>'null') FROM folder_organizer_operations "
            "JOIN folder_organizer_batches b USING(case_id,batch_id) WHERE case_id=? AND batch_id<>? "
            "AND status IN ('moved','copied','undoing')",
            (batch["root"], batch["root_id"], batch["bound_at"], case_id, batch_id),
        ):
            for path in (src,) if status == "copied" else (src, dst):
                for p in Path(path).parents:
                    relative = p.as_posix()
                    if relative in candidates:
                        if compatible and status == "moved":
                            shared.setdefault(relative, set()).add(other)
                        else:
                            candidates.discard(relative)
            if not candidates:
                break
        for relative in sorted(candidates, key=lambda p: p.count("/"), reverse=True):
            key = str(root / relative)
            identity = parents.get(key)
            if not identity or key in removed:
                continue
            try:
                with _file(root, root_id, relative, parents=parents) as folder:
                    if not _empty_source(folder, identity):
                        continue
                    mode = stat.S_IMODE(folder.info().st_mode) & 0o777
                    # Persist intent before rmdir so a crash cannot strand a file
                    # whose original parent is needed by undo.
                    parents[":removing"] = [key, mode]
                    if relative in shared:
                        parents.setdefault(":shared", {})[key] = sorted(shared[relative])
                    _save_parents(conn, batch)
                    folder.verify_parent()
                    if _identity(folder.info()) == identity:
                        os.rmdir(folder.name, dir_fd=folder.fd)
                        removed[key] = mode
            except (_Conflict, OSError):
                # Occupied, replaced or inaccessible folders always stay put.
                continue
        parents.pop(":removing", None)
        parents[":cleanup_version"] = CLEANUP_VERSION
        _save_parents(conn, batch)


def _cleanup_dirs(conn, batch, root, copy_root):
    """Remove only still-empty directories created by this batch."""
    directories = [
        pair for row in _rows(conn, batch["case_id"], batch["batch_id"]) for pair in json.loads(row["created_dirs"])
    ]
    target_id = json.loads(batch["copy_id"] if copy_root else batch["root_id"])
    for relative, identity in sorted(directories, key=lambda pair: pair[0].count("/"), reverse=True):
        try:
            with _file(copy_root or root, target_id, relative) as folder:
                info = folder.info()
                if _identity(info) == identity and stat.S_ISDIR(info.st_mode) and not _linked(info):
                    os.rmdir(folder.name, dir_fd=folder.fd)
        except (_Conflict, OSError):
            # Parent removed, reused, no longer empty or no longer accessible.
            # Never force deletion or traverse someone else's contents.
            continue


def _run(get_db, case_id, batch_id, root, should_stop, progress, *, reverse=False):
    with case_folder_lock, get_db() as conn:
        batch = _batch(conn, case_id, batch_id)
        if batch is None:
            raise HTTPException(404, "未找到本案的整理记录")
        copy_root = Path(batch["copy_root"]) if batch["copy_root"] else None
        _roots(conn, case_id, root, copy_root, batch)
        if reverse and not batch["undo_requested"]:
            check_undo_order(conn, case_id, batch_id)
            conn.execute(
                "UPDATE folder_organizer_batches SET undo_requested=1 WHERE case_id=? AND batch_id=?",
                (case_id, batch_id),
            )
            batch["undo_requested"] = 1
            conn.commit()
        rows = _rows(conn, case_id, batch_id)
        batch["parents"] = json.loads(batch["parents"])
        if batch["parents"] and ":removing" in batch["parents"]:
            key, mode = batch["parents"].pop(":removing")
            if not os.path.lexists(key):
                batch["parents"][":removed"][key] = mode
            _save_parents(conn, batch)
    if batch["parents"] is not None:
        for row in rows:
            for folder, identity in json.loads(row["created_dirs"]):
                batch["parents"][str((copy_root or root) / folder)] = identity
    undoing = bool(batch["undo_requested"])
    allowed = _PENDING | {"moved", "copied"} if undoing else _PENDING
    remaining = [row for row in rows if row["status"] in allowed]
    done = len(rows) - len(remaining)
    if progress:
        progress(done, len(rows))
    for entry in reversed(remaining) if undoing else remaining:
        if should_stop and should_stop():
            break
        # Release the shared case lock between items, and re-read intent in case
        # a simultaneous recovery, cancellation or undo already handled it.
        with case_folder_lock, get_db() as conn:
            latest = conn.execute(
                "SELECT undo_requested FROM folder_organizer_batches WHERE case_id=? AND batch_id=?",
                (case_id, batch_id),
            ).fetchone()
            if not latest or latest["undo_requested"] != batch["undo_requested"]:
                break
            row = conn.execute(
                """SELECT * FROM folder_organizer_operations
                WHERE case_id=:case_id AND batch_id=:batch_id AND ordinal=:ordinal""",
                entry,
            ).fetchone()
            if row["status"] not in allowed:
                continue
            _roots(conn, case_id, root, copy_root, batch)
            try:
                _process(conn, batch, dict(row), root, copy_root, should_stop)
            except _Stopped:
                break
            conn.commit()
        done += 1
        if progress:
            progress(done, len(rows))
    if undoing and remaining:
        with case_folder_lock, get_db() as conn:
            _roots(conn, case_id, root, copy_root, batch)
            _cleanup_dirs(conn, batch, root, copy_root)
    elif not undoing and not copy_root and remaining and done == len(rows):
        cleanup(get_db, case_id, batch_id, root)
    return status(get_db, case_id, batch_id)


def execute(
    get_db, case_id, batch_id, root, items, *, copy_root=None, should_stop=None, progress=None, parents=None
):
    """Save the entire approved intent before the first filesystem change."""
    plan = [(item["id"], item["src"], item["dst"], json.dumps(item["version"])) for item in items]
    if not batch_id or not plan or len({row[0] for row in plan}) != len(plan):
        raise HTTPException(409, "整理批次为空或包含重复文件编号")
    with case_folder_lock, get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = _batch(conn, case_id, batch_id)
        copy = str(copy_root or "")
        if existing:
            previous = [(r["id"], r["src"], r["dst"], r["version"]) for r in _rows(conn, case_id, batch_id)]
            if (existing["root"], existing["copy_root"], previous) != (str(root), copy, plan):
                raise HTTPException(409, "整理批次已使用，不能更改确认过的方案")
            conn.rollback()
            return status(get_db, case_id, batch_id)
        source_id, copy_id, bound_at = _roots(conn, case_id, root, copy_root)
        conn.execute(
            """INSERT INTO folder_organizer_batches
            (case_id,batch_id,root,root_id,copy_root,copy_id,bound_at,parents) VALUES(?,?,?,?,?,?,?,?)""",
            (
                case_id,
                batch_id,
                str(root),
                json.dumps(source_id),
                copy,
                json.dumps(copy_id),
                bound_at,
                json.dumps(parents, ensure_ascii=False),
            ),
        )
        sources = Counter(path_key(item[1]) for item in plan)
        targets = Counter(path_key(item[2]) for item in plan)
        for ordinal, (key, src, dst, version) in enumerate(plan):
            error = ""
            if not valid_relative(src) or not valid_relative(dst):
                error = "文件路径无效或含不可移植的名称"
            elif path_key(Path(src).suffix) != path_key(Path(dst).suffix):
                error = "不能更改原文件扩展名"
            elif (
                sources[path_key(src)] > 1
                or targets[path_key(dst)] > 1
                or (not copy_root and path_key(dst) in sources)
            ):
                error = "批次内存在重复路径或目标与原件冲突"
            conn.execute(
                """INSERT INTO folder_organizer_operations
                (case_id,batch_id,ordinal,id,src,dst,version,status,error) VALUES(?,?,?,?,?,?,?,?,?)""",
                (case_id, batch_id, ordinal, key, src, dst, version, "failed" if error else "pending", error),
            )
        conn.commit()
    return _run(get_db, case_id, batch_id, root, should_stop, progress)


def recover(get_db, case_id, batch_id, root, *, should_stop=None, progress=None):
    return _run(get_db, case_id, batch_id, root, should_stop, progress)


def undo(get_db, case_id, batch_id, root, *, should_stop=None, progress=None):
    return _run(get_db, case_id, batch_id, root, should_stop, progress, reverse=True)
