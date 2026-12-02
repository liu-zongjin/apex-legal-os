"""Bounded, best-effort local coordinate indexing while reading PDF pages."""
import queue
import threading

_pages = queue.Queue(maxsize=8)
_start_lock = threading.Lock()
_started = False


def _work():
    from .case_source_preview import _local_ocr_lines
    while True:
        png, width, height = _pages.get()
        try:
            _local_ocr_lines(png, width, height)
        except Exception:
            # This is opportunistic work; failures must not stop the worker.
            pass
        finally:
            _pages.task_done()


def enqueue(png, width, height):
    """Drop work when busy; previews can always locate on demand."""
    global _started
    with _start_lock:
        if not _started:
            threading.Thread(target=_work, name='citation-prewarm', daemon=True).start()
            _started = True
    try:
        _pages.put_nowait((png, width, height))
    except queue.Full:
        pass
