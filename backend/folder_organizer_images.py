"""Local, request-scoped comparison of authorised evidence copies with PDF exhibits."""

from __future__ import annotations

from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from time import monotonic
from typing import Tuple

import pymupdf as fitz
from PIL import Image, ImageChops

_MAX_BYTES = 100 * 1024 * 1024
_MAX_PIXELS = 18_000_000
_MAX_IMAGES = 480
_THUMB = (112, 160)
_FORMATS = ("PNG", "JPEG", "WEBP", "BMP")
_RASTER = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
_Location = Tuple[str, int]
_FULL = fitz.Rect(0, 0, 1, 1)


def _placements(page, entries):
    """Read every draw, including repeated crops of one resource on the same page.

    get_image_bbox() loses the PDF clipping path. Use the same read-only MuPDF
    filter as PyMuPDF's image reporter, retaining the scissor for each draw.
    An unavailable filter, unsupported clip or ambiguous form fails closed.
    """
    from pymupdf import mupdf

    resources = {e[7]: e for e in entries}
    if len(resources) != len(entries) or any(e[-1] for e in entries):
        raise ValueError("ambiguous image resource")
    for drawing in page.get_drawings(extended=True):
        if drawing["type"] == "clip" and [item[0] for item in drawing["items"]] != ["re"]:
            raise ValueError("unsupported nonrectangular crop")
    draws = []

    class Observer(mupdf.PdfSanitizeFilterOptions2):
        def __init__(self):
            super().__init__()
            self.use_virtual_image_filter()

        def image_filter(self, ctx, ctm, name, image, scissor):
            if len(draws) <= 64:
                matrix = fitz.Matrix(ctm.a, ctm.b, ctm.c, ctm.d, ctm.e, ctm.f)
                clip = fitz.Rect(scissor.x0, scissor.y0, scissor.x1, scissor.y1)
                draws.append((name, matrix, clip))

    pdf = page._pdf_page()
    opts = fitz._make_PdfFilterOptions(instance_forms=1, no_update=1, sanitize=1, sopts=Observer())
    mupdf.pdf_filter_page_contents(pdf.doc(), pdf, opts)
    if len(draws) > 64:
        raise ValueError("too many image placements")
    # A later opaque fill can hide an image even without a clip. Skip ambiguous
    # pages rather than counting the invisible bytes beneath the overlay.
    paint = page.get_bboxlog()
    order = [n for n, (kind, _) in enumerate(paint) if kind == "fill-image"]
    if not draws and all(fitz.Rect(paint[n][1]).get_area() < page.rect.get_area() * 0.07 for n in order):
        # Inline signature stamps on otherwise text-only pages are not exhibits.
        return
    if len(order) != len(draws):
        raise ValueError("inconsistent image visibility")
    blocked = []
    crop = page.rect * page.derotation_matrix * ~page.transformation_matrix
    for n, (name, matrix, clip) in reversed(list(zip(order, draws))):
        if max(abs(matrix.b), abs(matrix.c)) > 0.001 and max(abs(matrix.a), abs(matrix.d)) > 0.001:
            raise ValueError("skewed image")
        displayed = (_FULL * matrix) & clip & crop
        if displayed.is_empty:
            continue
        for kind, bounds in paint[n + 1 :]:
            if kind in ("fill-path", "fill-shade", "fill-image-mask"):
                blocked.append(fitz.Rect(bounds) * ~page.transformation_matrix)
        del paint[n:]
        if any((displayed & rect).get_area() > 0.05 * displayed.get_area() for rect in blocked):
            raise ValueError("image obscured by another object")
        blocked.append(displayed)
        if displayed.get_area() < crop.get_area() * 0.07:
            continue
        yield resources[name], (displayed * ~matrix) & _FULL


def _covers(target, parts, size):
    """Check geometric union in image coordinates, allowing one pixel of rounding."""
    dx, dy = 1 / size[0], 1 / size[1]
    edges = sorted({target.x0, target.x1, *(x for part in parts for x in (part.x0, part.x1))})
    for left, right in zip(edges, edges[1:]):
        if right - left <= dx:
            continue
        y = target.y0
        for y0, y1 in sorted((part.y0, part.y1) for part in parts if part.x0 <= left and part.x1 >= right):
            if y0 > y + dy:
                return False
            y = max(y, y1)
        if y < target.y1 - dy:
            return False
    return bool(parts)


def _eligible(w: int, h: int) -> bool:
    return min(w, h) >= 180 and 100_000 <= w * h <= _MAX_PIXELS


def _thumbnail(image: Image.Image) -> Image.Image | None:
    if not _eligible(*image.size) or getattr(image, "is_animated", False):
        return None
    if "transparency" in image.info or ("A" in image.getbands() and image.getextrema()[-1][0] != 255):
        return None
    thumb = image.resize(_THUMB, Image.Resampling.BOX).convert("RGB")
    thumb.info.clear()
    gray = thumb.convert("L")
    # Require detail spread across the page. A letterhead on a blank page is insufficient.
    if gray.entropy() < 0.65:
        return None
    occupied = 0
    for y in range(0, gray.height, 40):
        for x in range(0, gray.width, 28):
            lo, hi = gray.crop((x, y, x + 28, y + 40)).getextrema()
            occupied += hi - lo >= 30
    return thumb if occupied >= 5 else None


def _same(left: Image.Image, right: Image.Image) -> bool:
    # Same native dimensions are checked by the lookup. Reject even local edits
    # (e.g. a different message in a screenshot with the same surrounding chat).
    diff = ImageChops.difference(left, right)
    peak = max(hi for _, hi in diff.getextrema())
    if not peak:
        return True
    if peak > 12:
        return False
    error = sum((i % 256) * n for i, n in enumerate(diff.histogram()))
    return error <= 0.85 * 3 * left.width * left.height and all(
        high <= 3 for _, high in diff.resize((8, 10), Image.Resampling.BOX).getextrema()
    )


def _embedded(doc, entry, jpeg_cache, indexing: bool) -> Image.Image | None:
    xref, mask, w, h = entry[:4]
    if mask:
        if any(doc.xref_get_key(mask, name)[1] != str(dim) for name, dim in (("Width", w), ("Height", h))):
            raise ValueError("inconsistent mask dimensions")
        alpha = fitz.Pixmap(doc, mask)
        if alpha.n != 1:
            raise ValueError("invalid transparency mask")
        opacity = alpha.samples
        if opacity.count(0) == w * h:
            return None
        if opacity.count(255) != w * h:
            raise ValueError("partially masked exhibit")
    # Avoid PNG encoding and decoding of large Flate streams.
    if entry[8] in ("", "FlateDecode"):
        pix = fitz.Pixmap(doc, xref)
        if pix.n not in (1, 3) or pix.alpha or (pix.width, pix.height) != (w, h):
            raise ValueError("unsupported embedded image")
        return _thumbnail(Image.frombytes("RGB" if pix.n == 3 else "L", (w, h), pix.samples_mv))
    if entry[8] != "DCTDecode":
        raise ValueError("unsupported PDF image compression")
    data = doc.extract_image(xref)["image"]
    digest = (w, h, sha256(data).digest())
    # The same high resolution JPEG often occurs in several scanned PDFs.
    # Store only thumbnails from the books. Do not retain original bytes.
    if digest in jpeg_cache:
        return jpeg_cache[digest]
    with Image.open(BytesIO(data), formats=("JPEG",)) as image:
        if image.size != (w, h):
            raise ValueError("inconsistent JPEG dimensions")
        thumb = _thumbnail(image)
    if indexing and thumb and len(jpeg_cache) < _MAX_IMAGES:
        jpeg_cache[digest] = thumb
    return thumb


def _ink(thumb, visible):
    """Normalise dark local strokes in a fully visible central box, ignoring exposure."""
    if thumb is None or min(visible.width, visible.height) < 0.8:
        return None
    import numpy as np
    from PIL import ImageFilter

    w, h = thumb.size
    x, y = w // 6, h // 8
    if not visible.contains(fitz.Rect(x / w, y / h, 1 - x / w, 1 - y / h)):
        return None
    center = thumb.convert("L").crop((x, y, w - x, h - y))
    background = np.asarray(center.filter(ImageFilter.GaussianBlur(2)), dtype=np.float32)
    ink = np.clip(background - np.asarray(center) - 1, 0, 16).ravel()
    norm = float(np.sqrt(ink @ ink))
    return ink / norm if norm > 80 else None


class ImageIndex:
    """Bounded thumbnail index for a single case. Never opens paths from document content."""

    def __init__(self):
        self.complete = True
        self._by_size = defaultdict(list)
        self._queried_sizes = set()
        self._jpeg_cache = {}
        self._keys = set()
        self._count = 0
        self._remaining = 45.0

    def add_book(self, path: Path, key: str) -> None:
        if not self.complete or key in self._keys:
            return
        # Another book might show the same exhibit under a different party.
        self.complete = self._index_pdf(path, key)

    def _index_pdf(self, path, key, *, sizes=None):
        if key and self._count < _MAX_IMAGES and key not in self._keys:
            self._scan(path, key, sizes=sizes)
        return key in self._keys

    def add_compilation(self, path: Path, key: str) -> bool:
        """After the formal pass, an unreadable compilation need not discard other hints."""
        # Only raster queries enter this second pass. A different native
        # size can never match, so it need not spend the image budget.
        return self.complete and self._index_pdf(path, key, sizes=self._queried_sizes or None)

    def match(self, path: Path, *, partial=None) -> list[_Location]:
        """Report only books covering all substantive images on every page."""
        return self._scan(path, None, partial=partial) if self.complete and self._count else []

    def similar_pages(self, path: Path, deadline: float) -> list[_Location]:
        """Weak page hints only. Never use these as exact matches or proof of a filer."""
        if not self.complete or self._count < 3 or path.suffix.lower() != ".pdf":
            return []
        return self._scan(path, None, similar_until=deadline)

    def similar_photo(self, path: Path, deadline: float) -> list[_Location]:
        """Find a single possible page after scan enhancement. Never count as an exact match."""
        if not self.complete or not self._count or path.suffix.lower() not in _RASTER:
            return []
        return self._scan(path, None, similar_until=deadline)

    def _similar_photo(self, image, deadline):
        if image.size not in self._by_size or not _eligible(*image.size):
            return []
        source = _thumbnail(image)
        vector = _ink(source, _FULL)
        if vector is None:
            return []
        best, second, winner = 0.0, 0.0, None
        light = source.convert("L").resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
        for thumb, loc, clip in self._by_size[image.size]:
            if monotonic() >= deadline:
                return []
            if clip.get_area() < 0.95:
                continue
            # Similar templates and shifted screenshots are not scan enhancements.
            if abs(thumb.convert("L").resize((1, 1), Image.Resampling.BOX).getpixel((0, 0)) - light) < 20:
                continue
            candidate = _ink(thumb, clip)
            if candidate is None:
                continue
            score = float(vector @ candidate)
            if score > best:
                best, second, winner = score, best, loc
            else:
                second = max(second, score)
        return [winner] if best >= 0.78 and best - second >= 0.15 and monotonic() < deadline else []

    def _scan(self, path: Path, key: str | None, *, similar_until=None, partial=None, sizes=None) -> list[_Location]:
        started = monotonic()
        deadline = started + min(self._remaining, 16 if key else 8)
        if similar_until is not None:
            deadline = min(deadline, started + 3, similar_until)
        try:
            path = Path(path)
            if (
                started >= deadline
                or path.is_symlink()
                or not path.is_file()
                or path.stat().st_size > _MAX_BYTES
            ):
                return []
            ext = path.suffix.lower()
            if ext in _RASTER and not key:
                with Image.open(path, formats=_FORMATS) as image:
                    if similar_until is not None:
                        return self._similar_photo(image, deadline)
                    if partial is not None:
                        self._queried_sizes.add(image.size)
                    if image.size in self._by_size:
                        return sorted(self._lookup(image.size, _thumbnail(image), partial=partial))
            if ext == ".pdf":
                with fitz.open(path) as doc:
                    if (
                        doc.is_pdf
                        and not doc.is_repaired
                        and not doc.needs_pass
                        and 0 < len(doc) <= (480 if key else 128)
                    ):
                        if similar_until is not None:
                            return self._similar_sequence(doc, deadline)
                        return self._pdf(doc, key, deadline, sizes=sizes)
        except Exception:
            # Unsupported, corrupt or unavailable copies must not abort the case preview.
            return []
        finally:
            self._remaining -= monotonic() - started
        return []

    def _lookup(self, size, thumb, visible=_FULL, *, partial=None) -> set[_Location]:
        if thumb is None or visible.width * size[0] < 100 or visible.height * size[1] < 100:
            return set()
        parts = defaultdict(list)
        for other, (book, page), clip in self._by_size[size]:
            overlap = visible & clip
            if not overlap.is_empty and (other is thumb or _same(other, thumb)):
                parts[book].append((page, overlap))
        # A long screenshot may only be shown in part. These locations are
        # useful for comparison, never to identify the filer of the full image.
        if partial is not None:
            partial.extend(
                (book, page)
                for book, pieces in parts.items()
                for page, rect in pieces
                if rect.get_area() >= 0.1
                and rect.get_area() * size[0] * size[1] >= 100_000
                and min(rect.width * size[0], rect.height * size[1]) >= 100
            )
        return {
            (book, page)
            for book, pieces in parts.items()
            if _covers(visible, [part for _, part in pieces], size)
            for page, _ in pieces
        }

    def _similar_sequence(self, doc, deadline):
        # A scanned sequence must line up in full, in order, in a single volume.
        # Refuse templates, repeated pages, multi-panel sheets and ambiguous ties.
        if not 3 <= len(doc) <= min(64, self._count):
            return []
        counts = Counter(loc for group in self._by_size.values() for _, loc, _ in group)
        cache, hits, total = {}, [], 0.0
        for page in doc:
            if monotonic() >= deadline:
                return []
            entries = page.get_images(full=True)
            if len(entries) != 1 or len(page.get_text().strip()) > 32:
                return []
            placements = list(_placements(page, entries))
            if len(placements) != 1:
                return []
            entry, visible = placements[0]
            w, h = entry[2:4]
            if not entry[0] or not _eligible(w, h):
                return []
            vector = _ink(_embedded(doc, entry, self._jpeg_cache, False), visible)
            if vector is None:
                return []
            best, second, winner = 0.0, 0.0, None
            for (bw, bh), group in self._by_size.items():
                if abs(bw * h / (bh * w) - 1) > 0.01:
                    continue
                for thumb, loc, clip in group:
                    if monotonic() >= deadline:
                        return []
                    if counts[loc] != 1:
                        continue
                    if loc not in cache:
                        cache[loc] = _ink(thumb, clip)
                    if cache[loc] is None:
                        continue
                    score = float(vector @ cache[loc])
                    if score > best:
                        best, second, winner = score, best, loc
                    else:
                        second = max(second, score)
            if best < 0.56 or best - second < 0.12:
                return []
            if hits and winner != (hits[-1][0], hits[-1][1] + 1):
                return []
            hits.append(winner)
            total += best
        return hits if total >= 0.73 * len(doc) and monotonic() < deadline else []

    def _pdf(self, doc, key: str | None, deadline: float, *, sizes=None) -> list[_Location]:
        cache = {}
        pending = []
        hits = set()
        common = None
        pixels = 0
        for number, page in enumerate(doc, 1):
            entries = page.get_images(full=True)
            if monotonic() >= deadline or len(entries) > 64:
                return []
            if not key and (not entries or len(page.get_text().strip()) > 32):
                return []
            found = False
            for entry, visible in _placements(page, entries):
                xref, _, w, h = entry[:4]
                if sizes is not None and (w, h) not in sizes:
                    continue
                if monotonic() >= deadline or not xref or w * h > _MAX_PIXELS:
                    return []
                if not _eligible(w, h) or (not key and (w, h) not in self._by_size):
                    if key:
                        continue
                    return []
                if xref not in cache:
                    pixels += w * h
                    if len(cache) >= _MAX_IMAGES or pixels > 1_200_000_000 or monotonic() >= deadline:
                        return []
                    cache[xref] = _embedded(doc, entry, self._jpeg_cache, bool(key))
                item = cache[xref]
                if key:
                    if item is not None:
                        pending.append(((w, h), item, (key, number), visible))
                        if self._count + len(pending) > _MAX_IMAGES:
                            return []
                else:
                    locations = self._lookup((w, h), item, visible)
                    if not locations:
                        return []
                    keys = {book for book, _ in locations}
                    common = keys if common is None else common & keys
                    if not common:
                        return []
                    hits.update(locations)
                    found = True
            if not key and not found:
                return []
        if monotonic() >= deadline:
            return []
        if key:
            self._keys.add(key)
            for size, thumb, location, visible in pending:
                self._by_size[size].append((thumb, location, visible))
            self._count += len(pending)
        return sorted(loc for loc in hits if common and loc[0] in common)
