"""Recognize an in-place macOS home migration without following copied folders elsewhere."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
from typing import NamedTuple

from . import case_folder_native as native
from .case_folder_recovery import _created_after_binding, _db_identity, _identity, _safe_target


class _Candidate(NamedTuple):
    row: dict
    path: Path
    info: os.stat_result
    volume: str
    locator: str


def _candidate(row, source_volume=None):
    try:
        platform, volume, token, birth = json.loads(row['native_locator'])
        if (platform != 'darwin' or not volume or not token or not birth
                or (source_volume and volume != source_volume)
                or not _identity(row['inode']) or not _identity(row['device_id'])):
            return None
        path = Path(row['real_path'])
        home = Path.home().resolve(strict=True)
        if home not in path.parents or not _safe_target(path):
            return None
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or (info.st_dev == _identity(row['device_id']) and info.st_ino == _identity(row['inode']))
                or info.st_dev != home.stat().st_dev or info.st_birthtime != birth
                or _created_after_binding(info, row['updated_at'])
                or not os.access(path, os.R_OK | os.W_OK | os.X_OK)):
            return None
        fresh = native.capture(path, info)
        # A bookmark may resolve by name on a new disk. It is only one signal.
        if not fresh or json.loads(fresh)[1] == volume or native.locate(row['native_locator']) != path:
            return None
        return _Candidate(row, path, info, volume, fresh)
    except (OSError, RuntimeError, AttributeError, TypeError, ValueError):
        return None


def _archive_evidence(conn, candidate):
    """Bound the extra I/O to a few small, local, already archived files."""
    evidence = None
    for relative, absolute, size, digest in conn.execute(
            """SELECT relative_path,absolute_path,size_bytes,sha256 FROM case_manager_files
               WHERE case_id=? AND size_bytes BETWEEN 1 AND 4194304 AND length(sha256)=64
               ORDER BY size_bytes,id LIMIT 8""", (candidate.row['case_id'],)):
        file = candidate.path / relative
        try:
            if (candidate.path not in file.parents or file != Path(absolute)
                    or file.resolve(strict=True) != file):
                continue
            info = file.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_dev != candidate.info.st_dev
                    or getattr(info, 'st_flags', 0) & getattr(stat, 'SF_DATALESS', 0x40000000)):
                continue
            evidence = False
            if info.st_size == size:
                with os.fdopen(os.open(file, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
                    if os.path.samestat(info, os.fstat(stream.fileno())) and hashlib.sha256(
                            stream.read(size + 1)).hexdigest() == digest:
                        return True
        except (OSError, RuntimeError, ValueError):
            continue
    return evidence


def _refresh(conn, candidate, stamp):
    row, path, info, _, locator = candidate
    current = path.lstat()
    if (not _safe_target(path) or not os.path.samestat(info, current)
            or not native.matches(locator, path, current) or current.st_uid != os.getuid()
            or not os.access(path, os.R_OK | os.W_OK | os.X_OK)):
        return False
    inode = _db_identity(current.st_ino)
    changed = conn.execute(
        """UPDATE case_manager_folder_bindings SET device_id=?,inode=?,native_locator=?,
           status='active',last_verified_at=? WHERE case_id=? AND real_path=? AND device_id=?
           AND inode=? AND native_locator=? AND updated_at=?""",
        (_db_identity(current.st_dev), inode, locator, stamp, row['case_id'], row['real_path'],
         row['device_id'], row['inode'], row['native_locator'], row['updated_at']))
    if not changed.rowcount:
        return False
    # Preserve the original bind time and the verified lineage for saved drafts
    # only. Never make a task authorization valid on the new filesystem.
    conn.execute(
        """UPDATE case_manager_folder_migrations SET current_inode=?,current_locator=?
           WHERE case_id=? AND current_inode=? AND current_locator=?""",
        (inode, locator, row['case_id'], row['inode'], row['native_locator']))
    conn.execute(
        """INSERT INTO case_manager_folder_migrations
           (case_id,previous_inode,previous_locator,current_inode,current_locator) VALUES(?,?,?,?,?)""",
        (row['case_id'], row['inode'], row['native_locator'], inode, locator))
    return True


def recover_mac_home(get_db, binding):
    """Called only for an accessible but mismatched original, under the folder lock."""
    if sys.platform != 'darwin' or not binding.get('native_locator'):
        return False
    first = _candidate(binding)
    if not first:
        return False
    with get_db() as conn:
        peers = conn.execute(
            """SELECT * FROM case_manager_folder_bindings
               WHERE case_id<>? AND native_locator IS NOT NULL""", (binding['case_id'],)).fetchall()
        first_evidence = _archive_evidence(conn, first)
        if first_evidence is False:
            return False
        verified = [(first, first_evidence)]
        for row in peers:
            candidate = _candidate(dict(row), first.volume)
            if not candidate:
                continue
            evidence = _archive_evidence(conn, candidate)
            if evidence is not False:
                verified.append((candidate, evidence))
        # Two cases sharing a directory must not corroborate one another.
        multiple = (len({c.info.st_birthtime for c, _ in verified}) > 1
                    and len({c.path for c, _ in verified}) > 1)
        targets = [c for c, evidence in verified if multiple or evidence]
        if first not in targets:
            return False
        stamp = dt.datetime.now().replace(microsecond=0).isoformat(sep=' ')
        conn.execute('BEGIN IMMEDIATE')
        try:
            for candidate in targets:
                if not _refresh(conn, candidate, stamp):
                    conn.rollback()
                    return False
        except (OSError, RuntimeError):
            conn.rollback()
            return False
        conn.commit()
    return True
