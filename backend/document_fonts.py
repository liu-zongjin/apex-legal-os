"""Local Word font catalogue. Read only SFNT metadata, never load a glyph set."""
from __future__ import annotations

from functools import lru_cache
from hashlib import blake2s
import os
from pathlib import Path
import stat
import struct
from typing import NamedTuple


SFNT = (b"\x00\x01\x00\x00", b"true", b"OTTO")
MAX_CATALOG_BYTES = 128 * 1024 ** 2


class Font(NamedTuple):
    family: str
    weight: int
    path: Path
    aliases: tuple = ()
    face_index: int = 0
    style: str = "normal"
    local_only: bool = False
    has_han: bool = False
    fallback_aliases: tuple = ()


def _directories(platform):
    if platform == "darwin":
        yield Path.home() / "Library/Fonts"
        yield Path("/Library/Fonts")
        yield Path("/System/Library/Fonts")
        # Downloaded system fonts (including PingFang on recent macOS).
        yield from Path("/System/Library/AssetsV2").glob("com_apple_MobileAsset_Font[0-9]*")
        yield Path("/Applications/wpsoffice.app/Contents/Resources/office6/fonts")
    elif platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        yield local / "Microsoft/Windows/Fonts"
        yield Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        roots = [local] + [Path(os.environ[k]) for k in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(k)]
        for root in dict.fromkeys(roots):
            wps = root / "Kingsoft/WPS Office"
            yield wps / "office6/fonts"
            yield from wps.glob("[0-9]*/office6/fonts")


def _files(directory, depth=0):
    try:
        attrs = directory.lstat()
        if not stat.S_ISDIR(attrs.st_mode) or getattr(attrs, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            return
        with os.scandir(directory) as entries:
            for entry in sorted(entries, key=lambda e: e.name.casefold()):
                if entry.name.startswith("."):
                    continue
                if depth < 3 and entry.is_dir(follow_symlinks=False):
                    yield from _files(Path(entry.path), depth + 1)
                elif entry.name.lower().endswith((".ttf", ".otf", ".ttc", ".otc")):
                    yield Path(entry.path)
    except OSError:
        return


def _names(data):
    # Prefer a localized typographic family (16), retaining legacy Word family
    # names (1) and English spellings for matching documents from another OS.
    _, count, base = struct.unpack_from(">3H", data)
    names = []
    for index in range(count):
        platform, _, language, kind, length, offset = struct.unpack_from(">6H", data, 6 + 12 * index)
        if kind not in (1, 16) or platform not in (0, 3) or not 0 < length <= 256:
            continue
        start = base + offset
        if start + length > len(data):
            continue
        try:
            name = data[start:start + length].decode("utf-16-be").strip()
        except UnicodeDecodeError:
            continue
        if not name or name.startswith((".", "@")) or not name.isprintable() or any(c in name for c in '/\\:;{}<>"'):
            continue
        rank = {0x804: 0, 0x409: 1, 0x404: 2, 0xC04: 2}.get(language, 3)
        names.append((rank, kind != 16, name))
    return tuple(dict.fromkeys(n for _, _, n in sorted(names)))[:12]


def _face(source, base, size):
    source.seek(base)
    signature, count = struct.unpack(">4sH", source.read(6))
    if signature not in SFNT or not 1 <= count <= 256 or base + 12 + 16 * count > size:
        return None
    source.seek(base + 12)
    names, weight, style, has_han = (), 400, "normal", False
    for tag, _, offset, length in struct.iter_unpack(">4sIII", source.read(16 * count)):
        if offset + length > size:
            continue
        if tag == b"name" and 6 <= length <= 128 * 1024:
            source.seek(offset)
            names = _names(source.read(length))
        elif tag == b"OS/2" and length >= 64:
            source.seek(offset + 4)
            # OS/2 ulUnicodeRange2, bit 59 across the four ranges, declares
            # CJK Unified Ideographs even for families without a Chinese name.
            value, ranges, flags = struct.unpack(">H40xI12xH", source.read(60))
            has_han = bool(ranges & (1 << (59 - 32)))
            weight = value if 1 <= value <= 1000 else 400
            style = "italic" if flags & 0x201 else "normal"
    if names:
        return names, weight, style, has_han


@lru_cache(maxsize=2048)
def _metadata(path, device, inode, size, modified):
    with path.open("rb") as source:
        opened = os.fstat(source.fileno())
        if (opened.st_dev, opened.st_ino, opened.st_size, opened.st_mtime_ns) != (device, inode, size, modified):
            return ()
        signature, _, count = struct.unpack(">4sII", source.read(12))
        offsets = (0,)
        if signature == b"ttcf" and 1 <= count <= 64:
            offsets = struct.unpack(f">{count}I", source.read(4 * count))
        elif signature not in SFNT:
            return ()
        return tuple((index, face) for index, offset in enumerate(offsets)
                     if offset < size and (face := _face(source, offset, size)))


def _installed_faces(platform, download_limit):
    for directory in _directories(platform):
        for path in _files(directory):
            try:
                attrs = path.lstat()
                if not stat.S_ISREG(attrs.st_mode) or not 12 <= attrs.st_size <= MAX_CATALOG_BYTES:
                    continue
                faces = _metadata(path, attrs.st_dev, attrs.st_ino, attrs.st_size, attrs.st_mtime_ns)
            except (OSError, struct.error):
                continue
            for index, (names, weight, style, has_han) in faces:
                yield Font(names[0], weight, path, names[1:], index, style, attrs.st_size > download_limit, has_han)


def installed_fonts(platform, fixed, download_limit):
    result = dict(fixed)
    configured = {font.path: key for key, font in fixed.items()}
    seen = {(font.family.casefold(), font.weight, font.style) for font in fixed.values()}
    installed, native = set(), {}
    for font in _installed_faces(platform, download_limit):
        identity = (font.family.casefold(), font.weight, font.style)
        names = (font.family, *font.aliases)
        if font.face_index == 0 and font.path in configured:
            native[configured[font.path]] = names, font.has_han
        elif identity not in seen:
            # Stable IDs stay within JavaScript's exact integer range.
            digest = blake2s(os.fsencode(font.path) + bytes([font.face_index]), digest_size=6).digest()
            result[9 + int.from_bytes(digest, "big")] = font
            installed.update(name.casefold() for name in names)
        seen.add(identity)
        if len(result) >= 4096:
            break
    # A real SimSun, for example, takes precedence over the WPS fallback.
    for key, font in fixed.items():
        fallback = [n for n in font.aliases if n.casefold() not in installed]
        names, has_han = native.get(key, ((), font.has_han))
        aliases = dict.fromkeys(n for n in (*names, *fallback) if n != font.family)
        # The file's localized names are the same face. Only additional names
        # supplied by the host, e.g. FangSong for FangS-SC, change the metrics.
        exact = {n.casefold() for n in names}
        substitutes = tuple(n for n in fallback if exact and n.casefold() not in exact)
        result[key] = font._replace(aliases=tuple(aliases), has_han=has_han, fallback_aliases=substitutes)
    return result
