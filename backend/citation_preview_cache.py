"""Bounded, process-local reuse of verified PDF citation previews."""
from collections import OrderedDict
from functools import wraps
import os
from threading import Lock


_MAX_BYTES = 16 * 1024 * 1024
_MAX_ENTRIES = 24
_LOCATED = {'exact_text', 'local_ocr', 'partial_text', 'partial_ocr'}


def _file_version(path):
    stat = os.stat(path)
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def reuse_pdf_citation(render):
    """Reuse a rendered highlight only for the same file version and reference."""
    results = OrderedDict()
    lock = Lock()
    total_bytes = 0

    @wraps(render)
    def cached(path, page_number, quote, *, text_only=False):
        nonlocal total_bytes
        version = _file_version(path)
        key = (os.fspath(path), version, page_number, quote, text_only)
        with lock:
            if key in results:
                results.move_to_end(key)
                return results[key]

        result = render(path, page_number, quote, text_only=True) if text_only else render(path, page_number, quote)
        (image, status, focus), _ = result
        if status not in _LOCATED or focus is None or len(image) > _MAX_BYTES:
            return result
        try:
            if _file_version(path) != version:
                return result
        except OSError:
            return result

        with lock:
            previous = results.pop(key, None)
            if previous is not None:
                total_bytes -= len(previous[0][0])
            results[key] = result
            total_bytes += len(image)
            while total_bytes > _MAX_BYTES or len(results) > _MAX_ENTRIES:
                _, oldest = results.popitem(last=False)
                total_bytes -= len(oldest[0][0])
        return result

    return cached
