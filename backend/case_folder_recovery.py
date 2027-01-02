"""Verified recovery of renamed or moved case folders."""
from __future__ import annotations

import datetime as dt
from difflib import SequenceMatcher
import os
from pathlib import Path
import sqlite3
import stat as stat_module
import unicodedata
import uuid
from typing import Any, Callable

from fastapi import HTTPException

from . import case_folder_native as native
from .matter_local_links import JUDICIAL_PRESERVATION_ROLE

MAX_SIBLINGS = 2000
MAX_SUGGESTIONS = 5


def _identity(value: Any) -> int:
    if isinstance(value, str) and value.startswith('fsid:'):
        value = value[5:]
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _db_identity(value: int) -> int | str:
    return value if -(1 << 63) <= value < (1 << 63) else f'fsid:{value}'


def _normalized(name: str) -> str:
    return ''.join(c for c in unicodedata.normalize('NFKC', name).casefold() if c.isalnum())


def _created_after_binding(stat: os.stat_result, created_at: Any) -> bool:
    # macOS exposes birth time. A newer directory with a recycled inode cannot
    # be the original. Legacy rows/other filesystems may not supply birth time.
    birth = getattr(stat, 'st_birthtime', None)
    try:
        return bool(birth and created_at and birth > dt.datetime.fromisoformat(str(created_at)).timestamp() + 2)
    except (ValueError, OverflowError, OSError):
        return False


def missing_original(old: Path) -> bool:
    """A permission error or redirected ancestor is not proof of a move."""
    try:
        old.lstat()
    except FileNotFoundError:
        try:
            return old.parent.resolve(strict=False) == old.parent
        except (OSError, RuntimeError):
            return False
    except OSError:
        pass
    return False


def _safe_target(path: Path) -> bool:
    home = Path.home().resolve()
    return (path.is_absolute() and len(path.parts) >= 3 and path not in (home, home.parent)
            and not any(part.casefold() in {'.trash', '.trashes', '$recycle.bin', 'recycler'}
                        for part in path.parts)
            and path.resolve(strict=True) == path and not path.is_symlink())


def moved_candidate(binding: dict[str, Any]) -> dict[str, Any] | None:
    """Only native references may supply cross-parent paths, never client input."""
    locator = binding.get('native_locator')
    new = native.locate(locator) if locator else None
    if not new or new.parent == Path(binding['real_path']).parent:
        return None
    try:
        if not _safe_target(new):
            return None
        stat = new.stat()
        if (not stat_module.S_ISDIR(stat.st_mode) or not stat.st_ino or not stat.st_dev
                or stat.st_ino != _identity(binding.get('inode'))
                or stat.st_dev != _identity(binding.get('device_id'))
                or not native.matches(locator, new, stat)):
            return None
        return {'path': str(new), 'device_id': str(stat.st_dev), 'inode': str(stat.st_ino)}
    except (OSError, RuntimeError, ValueError):
        return None


def find_candidates(binding: dict[str, Any]) -> dict[str, Any]:
    old = Path(str(binding['real_path']))
    old_name = _normalized(old.name)
    inode, device = _identity(binding.get('inode')), _identity(binding.get('device_id'))
    candidates = []
    exact = []
    truncated = False
    try:
        if old.parent.resolve(strict=True) != old.parent:
            return {'parent_available': False, 'truncated': False, 'candidates': [], 'exact': []}
        with os.scandir(old.parent) as entries:
            for count, entry in enumerate(entries):
                if count >= MAX_SIBLINGS:
                    truncated = True
                    break
                if entry.name == old.name:
                    continue
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                    # Windows DirEntry.stat may return zero device and file IDs.
                    stat = os.stat(entry.path, follow_symlinks=False)
                    if not stat_module.S_ISDIR(stat.st_mode) or (os.name == 'nt' and
                            getattr(stat, 'st_reparse_tag', 0) & 0x20000000):
                        continue
                    if not os.access(entry.path, os.R_OK | os.W_OK | os.X_OK):
                        continue
                except OSError:
                    continue
                same_inode = bool(inode and int(stat.st_ino) == inode)
                same_device = bool(device and int(stat.st_dev) == device)
                if binding.get('status') == 'replaced' and not (same_inode and same_device):
                    continue
                identity_match = same_inode and same_device and not _created_after_binding(
                    stat, binding.get('updated_at') or binding.get('created_at'))
                name = _normalized(entry.name)
                similarity = SequenceMatcher(None, old_name, name, autojunk=False).ratio() if old_name and name else 0
                candidate = {
                    'name': entry.name, 'path': entry.path,
                    'device_id': str(stat.st_dev), 'inode': str(stat.st_ino),
                    'reason': '目录标识相近，请核对' if same_inode else '名称相近，请核对',
                }
                if identity_match:
                    exact.append(candidate)
                if same_inode or (min(len(name), len(old_name)) >= 2 and similarity >= 0.35):
                    candidates.append((1 if same_inode else 0, similarity, candidate))
    except (OSError, RuntimeError):
        return {'parent_available': False, 'truncated': False, 'candidates': [], 'exact': []}
    candidates.sort(key=lambda value: (-value[0], -value[1], value[2]['name']))
    return {'parent_available': True, 'truncated': truncated,
            'candidates': [value[2] for value in candidates[:MAX_SUGGESTIONS]], 'exact': exact}


def recover_binding(get_db: Callable, binding: dict[str, Any], candidate: dict[str, Any], *, automatic: bool) -> bool:
    """Change the binding and owned archive paths atomically, if still current."""
    old = Path(str(binding['real_path']))
    new = Path(str(candidate.get('path') or ''))
    locator = binding.get('native_locator')
    if new == old or (new.parent != old.parent and (not automatic or not locator)):
        raise HTTPException(status_code=400, detail='候选文件夹不在原父目录中')
    try:
        if not _safe_target(new) or not new.is_dir() or not os.access(new, os.R_OK | os.W_OK | os.X_OK):
            raise OSError('文件夹不可用')
        stat = new.stat()
    except (OSError, RuntimeError) as exc:
        raise HTTPException(status_code=409, detail='候选文件夹已变化，请重新检查') from exc
    if str(stat.st_dev) != str(candidate.get('device_id')) or str(stat.st_ino) != str(candidate.get('inode')):
        raise HTTPException(status_code=409, detail='候选文件夹已变化，请重新检查')
    if automatic and (not missing_original(old) or not stat.st_dev or not stat.st_ino
                      or _identity(binding.get('device_id')) != int(stat.st_dev)
                      or _identity(binding.get('inode')) != int(stat.st_ino)
                      or _created_after_binding(stat, binding.get('updated_at') or binding.get('created_at'))):
        return False
    fresh = native.capture(new, stat)
    if automatic and locator and (not fresh or not native.matches(locator, new, stat)):
        return False
    stamp = dt.datetime.now().replace(microsecond=0).isoformat(sep=' ')
    with get_db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT * FROM case_manager_folder_bindings WHERE case_id=?', (binding['case_id'],)).fetchone()
        if (not row or str(row['real_path']) != str(old)
                or _identity(row['device_id']) != _identity(binding.get('device_id'))
                or _identity(row['inode']) != _identity(binding.get('inode'))):
            conn.rollback()
            return False
        # Do not overwrite an original directory that reappeared after scanning.
        if automatic and (row['native_locator'] != locator or not missing_original(old)):
            conn.rollback()
            return False
        if not automatic:
            try:
                old_stat = old.stat()
                if (_identity(row['inode']) and int(old_stat.st_ino) == _identity(row['inode'])
                        and os.access(old, os.R_OK | os.W_OK | os.X_OK)):
                    conn.rollback()
                    return False
            except OSError:
                pass
        # Recheck while holding the database write lock; a suggested entry may
        # have been replaced since the first filesystem scan.
        try:
            current = new.lstat()
            if (not _safe_target(new) or not stat_module.S_ISDIR(current.st_mode)
                    or (automatic and locator and not native.matches(locator, new, current))
                    or int(current.st_dev) != int(stat.st_dev) or int(current.st_ino) != int(stat.st_ino)
                    or not os.access(new, os.R_OK | os.W_OK | os.X_OK)):
                conn.rollback()
                return False
        except (OSError, RuntimeError):
            conn.rollback()
            return False
        conn.execute('''UPDATE case_manager_folder_bindings SET folder_path=?,real_path=?,device_id=?,inode=?,
                     status='active',native_locator=?,last_verified_at=?,updated_at=? WHERE case_id=?''',
                     (str(new), str(new), _db_identity(int(stat.st_dev)), _db_identity(int(stat.st_ino)),
                      fresh, stamp, stamp, binding['case_id']))
        conn.execute("DELETE FROM case_manager_folder_migrations WHERE case_id=?", (binding['case_id'],))
        has_files = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='case_manager_files'").fetchone()
        if has_files:
            # Only a verified rename can move an SMS reference. Explicitly
            # selected files and shortcuts from other cases remain independent.
            judicial_links = {}
            if automatic and any(col[1] == 'reference_role'
                                 for col in conn.execute('PRAGMA table_info(case_manager_matter_local_links)')):
                for link in conn.execute('''SELECT l.id,l.path FROM case_manager_matter_local_links l
                        JOIN case_manager_preservations p ON p.id=l.preservation_id
                        WHERE p.case_id=? AND l.reference_role=? AND l.kind='file' ''',
                        (binding['case_id'], JUDICIAL_PRESERVATION_ROLE)):
                    judicial_links.setdefault(link['path'], []).append(link['id'])
            for file in conn.execute('SELECT id,absolute_path,category FROM case_manager_files WHERE case_id=?', (binding['case_id'],)):
                try:
                    suffix = Path(str(file['absolute_path'])).relative_to(old)
                except ValueError:
                    continue
                if '..' not in suffix.parts:
                    conn.execute('UPDATE case_manager_files SET absolute_path=? WHERE id=?', (str(new / suffix), file['id']))
                    if file['category'] == 'court_document':
                        for link_id in judicial_links.get(file['absolute_path'], ()):
                            # A pre-existing manual link to the destination wins.
                            conn.execute('UPDATE OR IGNORE case_manager_matter_local_links SET path=? WHERE id=?',
                                         (str(new / suffix), link_id))
        if not automatic and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='case_manager_local_file_index'").fetchone():
            # An explicitly chosen candidate may contain different files even
            # at the same relative paths; never reuse the old extracted text.
            conn.execute('DELETE FROM case_manager_local_file_index WHERE case_id=?', (binding['case_id'],))
        if automatic:
            conn.execute('''INSERT INTO case_manager_folder_recovery_notices(case_id,token,old_path,new_path)
                         VALUES(?,?,?,?) ON CONFLICT(case_id) DO UPDATE SET
                         token=excluded.token,old_path=excluded.old_path,new_path=excluded.new_path''',
                         (binding['case_id'], uuid.uuid4().hex, str(old), str(new)))
        else:
            conn.execute('DELETE FROM case_manager_folder_recovery_notices WHERE case_id=?', (binding['case_id'],))
        conn.commit()
    return True


def pending_notice(get_db: Callable, case_id: int) -> dict[str, Any] | None:
    try:
        with get_db() as conn:
            row = conn.execute('SELECT token,old_path,new_path FROM case_manager_folder_recovery_notices WHERE case_id=?', (case_id,)).fetchone()
        return dict(row) if row else None
    except sqlite3.OperationalError:
        return None


def consume_notice(get_db: Callable, case_id: int, token: str) -> dict[str, Any] | None:
    with get_db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT old_path,new_path FROM case_manager_folder_recovery_notices WHERE case_id=? AND token=?', (case_id, token)).fetchone()
        if row:
            conn.execute('DELETE FROM case_manager_folder_recovery_notices WHERE case_id=? AND token=?', (case_id, token))
        conn.commit()
    return dict(row) if row else None
