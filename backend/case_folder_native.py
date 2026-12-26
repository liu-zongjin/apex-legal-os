"""Persistent, local-only references for case directories. No marker files."""
from __future__ import annotations

import base64
import ctypes as c
import json
import os
from pathlib import Path
import re
import sys
from contextlib import contextmanager
from functools import lru_cache


def _function(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = result, args
    return fn


class _Mac:
    """CoreFoundation bookmarks, without PyObjC, UI or mounting offline disks."""
    def __init__(self):
        lib = c.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        ptr, index, flag = c.c_void_p, c.c_long, c.c_ubyte
        self.release = _function(lib, 'CFRelease', None, ptr)
        self.url = _function(lib, 'CFURLCreateFromFileSystemRepresentation', ptr, ptr, c.c_char_p, index, flag)
        self.path = _function(lib, 'CFURLGetFileSystemRepresentation', flag, ptr, flag, ptr, index)
        self.property = _function(lib, 'CFURLCopyResourcePropertyForKey', flag, ptr, ptr, ptr, ptr)
        self.uuid_key = ptr.in_dll(lib, 'kCFURLVolumeUUIDStringKey')
        self.local_key = ptr.in_dll(lib, 'kCFURLVolumeIsLocalKey')
        self.boolean = _function(lib, 'CFBooleanGetValue', flag, ptr)
        self.string = _function(lib, 'CFStringGetCString', flag, ptr, ptr, index, c.c_uint32)
        self.bookmark = _function(lib, 'CFURLCreateBookmarkData', ptr, ptr, ptr, c.c_ulong, ptr, ptr, ptr)
        self.length = _function(lib, 'CFDataGetLength', index, ptr)
        self.bytes = _function(lib, 'CFDataGetBytePtr', ptr, ptr)
        self.data = _function(lib, 'CFDataCreate', ptr, ptr, c.c_char_p, index)
        self.resolve = _function(lib, 'CFURLCreateByResolvingBookmarkData', ptr, ptr, ptr, c.c_ulong, ptr, ptr, ptr, ptr)

    @contextmanager
    def owned(self, obj):
        if not obj:
            raise OSError('Unavailable folder reference')
        try:
            yield obj
        finally:
            self.release(obj)

    def resource(self, url, key):
        value = c.c_void_p()
        if not self.property(url, key, c.byref(value), None):
            raise OSError('Unavailable volume property')
        return self.owned(value)

    def inspect(self, path, create):
        raw = os.fsencode(path)
        with self.owned(self.url(None, raw, len(raw), True)) as url:
            with self.resource(url, self.local_key) as local:
                if not self.boolean(local):
                    raise OSError('Not a local volume')
            buf = c.create_string_buffer(128)
            with self.resource(url, self.uuid_key) as uuid:
                if not self.string(uuid, buf, len(buf), 0x08000100):  # UTF-8
                    raise OSError('Missing volume UUID')
            bookmark = ''
            if create:
                with self.owned(self.bookmark(None, url, 0, None, None, None)) as data:
                    bookmark = base64.b64encode(c.string_at(self.bytes(data), self.length(data))).decode('ascii')
            return buf.value.decode('ascii'), bookmark

    def locate(self, volume, token):
        raw = base64.b64decode(token, validate=True)
        # A stale bookmark may resolve by name. Callers must check the identity
        # independently and issue a new bookmark only after a verified move.
        with self.owned(self.data(None, raw, len(raw))) as data:
            with self.owned(self.resolve(None, data, (1 << 8) | (1 << 9), None, None, None, None)) as url:
                buf = c.create_string_buffer(4096)
                if not self.path(url, True, buf, len(buf)):
                    raise OSError('Missing bookmark path')
                return Path(os.fsdecode(buf.value))


class _Descriptor(c.Structure):
    # FILE_ID_DESCRIPTOR has a 16-byte union aligned on an eight-byte boundary.
    _fields_ = [('size', c.c_uint32), ('kind', c.c_uint32), ('file_id', c.c_uint64 * 2)]


class _Windows:
    """Open a local directory by ID on its original volume, independent of drive letter."""
    def __init__(self):
        lib = c.WinDLL('kernel32', use_last_error=True)
        ptr, word, string = c.c_void_p, c.c_uint32, c.c_wchar_p
        self.open = _function(lib, 'CreateFileW', ptr, string, word, word, ptr, word, word, ptr)
        self.by_id = _function(lib, 'OpenFileById', ptr, ptr, ptr, word, word, ptr, word)
        self.final = _function(lib, 'GetFinalPathNameByHandleW', word, ptr, string, word, word)
        self.info = _function(lib, 'GetFileInformationByHandleEx', c.c_int, ptr, word, ptr, word)
        self.close = _function(lib, 'CloseHandle', c.c_int, ptr)

    @contextmanager
    def handle(self, value):
        if value in (None, c.c_void_p(-1).value):
            raise c.WinError(c.get_last_error())
        try:
            yield value
        finally:
            self.close(value)

    def directory(self, path):
        # FILE_READ_ATTRIBUTES, share read/write/delete, OPEN_EXISTING, BACKUP_SEMANTICS
        return self.handle(self.open(path, 0x80, 7, None, 3, 0x02000000, None))

    def name(self, handle, flags):
        buf = c.create_unicode_buffer(32768)
        if not 0 < self.final(handle, buf, len(buf), flags) < len(buf):
            raise OSError('Unavailable local path')
        return buf.value

    def inspect(self, path, create):
        with self.directory(str(path)) as handle:
            volume = self.name(handle, 1)[4:].partition('\\')[0]  # VOLUME_NAME_GUID
            if not re.fullmatch(r'Volume\{[0-9a-fA-F-]{36}\}', volume):
                raise OSError('Missing volume GUID')
            info = (c.c_uint64 * 3)()  # FILE_ID_INFO: volume serial, 128-bit ID
            if not self.info(handle, 18, c.byref(info), c.sizeof(info)):
                raise c.WinError(c.get_last_error())
            return volume, bytes(info)[8:].hex()

    def locate(self, volume, token):
        if not re.fullmatch(r'Volume\{[0-9a-fA-F-]{36}\}', volume) or not re.fullmatch('[0-9a-f]{32}', token):
            raise ValueError('Invalid Windows reference')
        desc = _Descriptor()
        desc.size = c.sizeof(desc)
        desc.file_id = (c.c_uint64 * 2).from_buffer_copy(bytes.fromhex(token))
        desc.kind = 2 if desc.file_id[1] else 0  # ExtendedFileIdType or FileIdType
        with self.directory('\\\\?\\' + volume + '\\') as root:
            with self.handle(self.by_id(root, c.byref(desc), 0x80, 7, None, 0x02000000)) as handle:
                name = self.name(handle, 0)
                if not name.startswith('\\\\?\\') or name[5:7] != ':\\':
                    raise OSError('Not a local drive path')
                return Path(name[4:])


@lru_cache(maxsize=1)
def _native():
    if sys.platform == 'darwin':
        return _Mac()
    if sys.platform == 'win32':
        return _Windows()
    raise OSError('Unsupported platform')


def _birth(stat):
    # Windows before Python 3.12 exposes creation time via st_ctime.
    return getattr(stat, 'st_birthtime', stat.st_ctime if sys.platform == 'win32' else None)


def capture(path, stat):
    birth = _birth(stat)
    if not birth or not stat.st_ino or not stat.st_dev:
        return None
    try:
        volume, token = _native().inspect(path, True)
        if volume and token and os.path.samestat(stat, path.stat()):
            return json.dumps([sys.platform, volume, token, birth])
    except (OSError, ValueError, AttributeError):
        pass  # Unsupported filesystems retain same-parent recovery.
    return None


def matches(locator, path, stat):
    try:
        platform, volume, token, birth = json.loads(locator)
        if platform != sys.platform or not birth or birth != _birth(stat):
            return False
        current, file_id = _native().inspect(path, False)
        return bool(volume and current == volume and token and (platform != 'win32' or token == file_id))
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def locate(locator):
    try:
        platform, volume, token, birth = json.loads(locator)
        if platform == sys.platform and volume and token and birth and isinstance(token, str):
            return _native().locate(volume, token)
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None
