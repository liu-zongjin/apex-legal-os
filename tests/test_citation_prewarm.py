"""Visual reading prewarms the same local page cache used by previews."""
from unittest.mock import patch

import fitz

from backend import case_source_preview, citation_prewarm, file_vision


def test_visual_page_prewarm_reuses_preview_recognition(tmp_path):
    path = tmp_path / 'anonymous.pdf'
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), 'Anonymous test page')
    document.save(path)
    document.close()
    recognized = [{'text': 'Anonymous test page', 'rect': (10, 10, 50, 20)}]
    with case_source_preview._ocr_lock:
        case_source_preview._ocr_cache.clear()
    with patch.object(case_source_preview, '_recognize_ocr_lines', return_value=recognized) as recognize:
        file_vision.render_page(path, 0, prewarm_citations=True)
        citation_prewarm._pages.join()
        with fitz.open(path) as original:
            page = original[0]
            scale = min(1.6, 1600 / max(page.rect.width, page.rect.height))
            pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, annots=True)
            assert case_source_preview._local_ocr_lines(pixmap.tobytes('png'), pixmap.width, pixmap.height) == recognized
        assert recognize.call_count == 1
