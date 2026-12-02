"""Anonymous page fixtures for local citation positioning."""
import io
import tempfile
import unittest
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import fitz
from PIL import Image, ImageDraw, ImageFont

from backend.case_source_preview import (
    CitationIndex, _citation_hits, _citation_pixmap, _local_ocr_lines, _recognize_ocr_lines,
    render_pdf_citation,
)


class CitationLocalizationTests(unittest.TestCase):
    def test_successful_empty_ocr_is_not_reported_as_unavailable(self):
        from types import SimpleNamespace
        png = io.BytesIO()
        Image.new('RGB', (10, 10), 'white').save(png, format='PNG')
        with patch('backend.native_helpers.macos_helper', return_value=None), \
             patch('backend.case_source_preview.shutil.which', side_effect=lambda name: '/fake/tesseract' if name == 'tesseract' else None), \
             patch('backend.case_source_preview.subprocess.run', return_value=SimpleNamespace(stdout=b'level\ttext\n')):
            self.assertEqual(_recognize_ocr_lines(png.getvalue(), 10, 10), [])

    def test_real_anonymous_chinese_scan(self):
        import shutil
        import subprocess
        font = Path('/System/Library/Fonts/Supplemental/Songti.ttc')
        tool = shutil.which('tesseract')
        if not font.is_file() or not tool:
            self.skipTest('local Chinese OCR fixture unavailable')
        try:
            langs = subprocess.run([tool, '--list-langs'], capture_output=True, text=True, check=True).stdout
        except (OSError, subprocess.SubprocessError):
            self.skipTest('local OCR cannot start')
        if 'chi_sim' not in langs:
            self.skipTest('local Chinese OCR language unavailable')
        with tempfile.TemporaryDirectory() as folder:
            image = Image.new('RGB', (1200, 900), 'white')
            quote = '原告提交材料证明双方签订工程施工合同'
            ImageDraw.Draw(image).text((50, 100), quote, font=ImageFont.truetype(str(font), 36), fill='black')
            png = io.BytesIO()
            image.save(png, format='PNG')
            path = Path(folder) / 'anonymous.pdf'
            document = fitz.open()
            document.new_page(width=1200, height=900).insert_image(fitz.Rect(0, 0, 1200, 900), stream=png.getvalue())
            document.save(path)
            document.close()
            # A LaunchAgent's PATH commonly excludes /usr/local/bin and /opt/homebrew/bin.
            # The existing OCR installation should still be found on macOS.
            with patch.dict(os.environ, {'PATH': '/usr/bin:/bin:/usr/sbin:/sbin'}), \
                 patch('backend.native_helpers.macos_helper', return_value=None):
                (_, status, focus), page = render_pdf_citation(path, 1, quote)
            self.assertEqual((status, page), ('local_ocr', 1))
            self.assertTrue(0.10 < focus < 0.25)
            with patch('backend.case_source_preview._recognize_ocr_lines', side_effect=AssertionError('cached page must be reused')):
                (_, status, focus), page = render_pdf_citation(path, 1, quote)
            self.assertEqual((status, page), ('local_ocr', 1))

    def test_simultaneous_page_recognition_is_shared(self):
        import time
        def recognize(*args):
            time.sleep(.05)
            return [{'text': '匿名材料', 'rect': (0, 0, 10, 10)}]
        with patch('backend.case_source_preview._recognize_ocr_lines', side_effect=recognize) as worker:
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: _local_ocr_lines(b'unique fixture bytes', 10, 10), range(4)))
            self.assertEqual(worker.call_count, 1)
            self.assertTrue(all(value == results[0] for value in results))

    def test_two_literal_anchors_tolerate_minor_ocr_difference(self):
        quote = '原告提交材料证明双方签订工程施工合同并约定验收完成后支付全部工程款项另行约定付款期限为项目竣工之日'
        text = quote[:16] + '不同文字' + quote[32:48] + '其他文字'
        hits, partial, strong = _citation_hits(CitationIndex([text]), quote)
        self.assertTrue(hits)
        self.assertTrue(partial)
        self.assertTrue(strong)

    def make_pdf(self, folder, pages):
        path = Path(folder) / '匿名.pdf'
        image = io.BytesIO()
        Image.new('RGB', (500, 500), 'white').save(image, format='PNG')
        document = fitz.open()
        for text, scanned in pages:
            page = document.new_page(width=500, height=500)
            if scanned:
                page.insert_image(page.rect, stream=image.getvalue())
            if text:
                page.insert_text((40, 50), text)
        document.save(path)
        document.close()
        return path

    def test_unique_text_and_other_page_are_located(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.make_pdf(folder, [('opening line', False), ('This is the cited contract provision.', False)])
            with patch('backend.case_source_preview._citation_pixmap', wraps=_citation_pixmap) as raster:
                (image, status, focus), page = render_pdf_citation(path, 1, 'cited contract provision')
            self.assertEqual(raster.call_count, 1)
            self.assertEqual((status, page), ('exact_text', 2))
            self.assertTrue(image.startswith(b'\x89PNG'))
            self.assertIsNotNone(focus)

    def test_duplicate_match_is_never_highlighted(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.make_pdf(folder, [('other', False), ('duplicate phrase here', False), ('duplicate phrase here', False)])
            (_, status, focus), page = render_pdf_citation(path, 1, 'duplicate phrase')
            self.assertEqual((status, page, focus), ('ambiguous', 1, None))

    def test_scanned_mixed_page_uses_local_ocr(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.make_pdf(folder, [('1', True)])
            with patch('backend.case_source_preview._local_ocr_lines', return_value=[
                {'text': '匿名合同约定支付工程款', 'rect': (20, 60, 250, 80)},
            ]) as local:
                (_, status, focus), _ = render_pdf_citation(path, 1, '匿名合同约定支付工程款')
            self.assertEqual(status, 'local_ocr')
            self.assertIsNotNone(focus)
            local.assert_called_once()

    def test_native_hit_is_not_claimed_unique_before_scanned_pages_checked(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.make_pdf(folder, [('unrelated', False), ('cited contract provision', False), ('', True)])
            with patch('backend.case_source_preview._local_ocr_lines', return_value=[
                {'text': 'cited contract provision', 'rect': (20, 60, 250, 80)},
            ]):
                (_, status, focus), _ = render_pdf_citation(path, 1, 'cited contract provision')
            self.assertEqual((status, focus), ('ambiguous', None))
            with patch('backend.case_source_preview._local_ocr_lines', return_value=None):
                (_, status, focus), _ = render_pdf_citation(path, 1, 'cited contract provision')
            self.assertEqual((status, focus), ('unavailable', None))

    def test_unreadable_initial_scan_cannot_claim_another_page_is_unique(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.make_pdf(folder, [('', True), ('cited contract provision', False)])
            with patch('backend.case_source_preview._local_ocr_lines', return_value=None):
                (_, status, focus), page = render_pdf_citation(path, 1, 'cited contract provision')
            self.assertEqual((status, page, focus), ('unavailable', 1, None))

    def test_partial_match_is_marked_approximate_and_duplicates_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.make_pdf(folder, [('', True)])
            quote = '合同签订后被告应当在收到工程验收确认书之日起十日内支付全部合同款项'
            line = {'text': quote[:32], 'rect': (20, 60, 280, 80)}
            with patch('backend.case_source_preview._local_ocr_lines', return_value=[line]):
                (_, status, focus), _ = render_pdf_citation(path, 1, quote)
            self.assertEqual(status, 'partial_ocr')
            self.assertIsNotNone(focus)
            duplicate = {**line, 'rect': (20, 120, 280, 140)}
            # Bypass the successful browser-preview cache to exercise another OCR outcome.
            with patch('backend.case_source_preview._local_ocr_lines', return_value=[line, duplicate]):
                (_, status, focus), _ = render_pdf_citation.__wrapped__(path, 1, quote)
            self.assertEqual(status, 'ambiguous')
            self.assertIsNone(focus)

    def test_two_strong_anchors_on_recorded_page_do_not_scan_other_pages(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.make_pdf(folder, [('', True), ('', True)])
            quote = '原告提交材料证明双方签订工程施工合同并约定验收完成后支付全部工程款项另行约定付款期限为项目竣工之日'
            line = {'text': quote[:16] + '不同文字' + quote[32:48], 'rect': (20, 60, 280, 80)}
            with patch('backend.native_helpers.macos_helper', return_value=None), \
                 patch('backend.case_source_preview._local_ocr_lines', side_effect=[[], [line]]) as local:
                (_, status, focus), page = render_pdf_citation(path, 1, quote)
            self.assertEqual((status, page), ('partial_ocr', 1))
            self.assertIsNotNone(focus)
            self.assertEqual(local.call_count, 2)
            fast, fallback = local.call_args_list
            self.assertEqual(fast.args, fallback.args)
            self.assertEqual(fast.kwargs, {'language': 'chi_sim'})
            self.assertEqual(fallback.kwargs, {})

    def test_chinese_lookup_reuses_the_multilingual_prewarm(self):
        content = b'unique anonymous multilingual prewarm fixture'
        lines = [{'text': '匿名合同约定支付工程款', 'rect': (20, 60, 250, 80)}]
        with patch('backend.case_source_preview._recognize_ocr_lines', return_value=lines) as recognize:
            self.assertEqual(_local_ocr_lines(content, 50, 50), lines)
            self.assertEqual(_local_ocr_lines(content, 50, 50, language='chi_sim'), lines)
            recognize.assert_called_once()

    def test_cross_page_budget_keeps_unconfirmed_location_unhighlighted(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.make_pdf(folder, [('cover', False), ('cited contract provision', False), ('', True)])
            with patch('backend.case_source_preview.time.monotonic', side_effect=[0, 31]), \
                 patch('backend.case_source_preview._local_ocr_lines') as local:
                (_, status, focus), page = render_pdf_citation(path, 1, 'cited contract provision')
            self.assertEqual((status, page, focus), ('scan_limit', 1, None))
            local.assert_not_called()
