"""Anonymous mixed-document checks. Neither the model nor OCR is contacted."""
import io
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import fitz
from fastapi import HTTPException
from PIL import Image

from backend import ai_capabilities, file_vision
from backend.case_page_reader import local_scan_head, read_pages, scan_page_leads, search_pdf


class CasePageReaderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / 'snapshot.pdf'
        self.source = '材料/匿名合同.pdf'
        self.parse = Mock(side_effect=AssertionError('No OCR expected'))
        self.model = AsyncMock(side_effect=AssertionError('No model call expected'))
        with fitz.open() as doc:
            doc.new_page().insert_text((20, 60), 'Rent terms')
            for shade in (20, 200):
                pixels = io.BytesIO()
                Image.new('L', (30, 40), shade).save(pixels, format='PNG')
                page = doc.new_page(width=300, height=400)
                page.insert_image(page.rect, stream=pixels.getvalue())
                if shade == 20:
                    page.insert_text((20, 60), 'Caption')
                    last = doc.new_page()
                    last.insert_text((20, 60), 'RENT 8 0 0 0')
                    last.insert_text((20, 90), '【第 999 页】', fontname='china-s')
            doc.save(self.file)

    async def read(self, **options):
        return await read_pages(self.file, self.source, '租金', 'deepseek-flash', self.parse, self.model, **options)

    @unittest.skipUnless(importlib.util.find_spec('cv2'), 'optional local image matcher')
    def test_local_shape_search_locates_interior_page_without_reading_text_or_calling_ocr(self):
        from tests.benchmark_case_folder_recall import middle_pages, write_source
        case = list(middle_pages())[7]
        write_source(self.file.parent, self.file.name, case.scan_packet, range(1, 15), {})
        self.assertEqual(search_pdf(self.file, [case.topic], 100), ([], 14))
        with patch('backend.case_source_preview._recognize_ocr_lines') as ocr, \
             patch.object(fitz.TOOLS, 'store_shrink', wraps=fitz.TOOLS.store_shrink) as trim:
            pages, checked = scan_page_leads(self.file, case.topic, 100)
            self.assertEqual(checked, 12)
            self.assertEqual(pages[0], case.page)
            self.assertLessEqual(len(pages), 2)
            self.assertTrue(trim.called)
            self.assertTrue(all(0 < c.args[0] < 100 for c in trim.call_args_list))
            ocr.assert_not_called()
        with patch.dict('sys.modules', {'cv2': None}):
            self.assertEqual(scan_page_leads(self.file, case.topic, 100), ([], 0))

    def test_scan_comparison_skips_native_pages_and_limits_samples_on_long_scans(self):
        with fitz.open() as doc:
            for _ in range(24):
                doc.new_page().insert_text((20, 50), 'Original text')
            doc.save(self.file)
        with patch('backend.case_page_reader._match_scan_pages') as compare:
            self.assertEqual(scan_page_leads(self.file, '装修保证金', 100), ([], 0))
            compare.assert_not_called()
        with fitz.open() as doc:
            pixels = io.BytesIO()
            Image.new('L', (20, 30), 200).save(pixels, format='PNG')
            for _ in range(120):
                page = doc.new_page()
                page.insert_image(page.rect, stream=pixels.getvalue())
            doc.save(self.file)
        with patch('backend.case_page_reader._match_scan_pages', return_value=([], 16)) as compare:
            self.assertEqual(scan_page_leads(self.file, '装修保证金', 100), ([], 16))
            indices = compare.call_args.args[-1]
            self.assertEqual((len(indices), min(indices), max(indices)), (16, 1, 118))
            self.assertEqual(scan_page_leads(self.file, 'a', 100), ([], 0))
            self.assertEqual(scan_page_leads(self.file, '装修保证金', 5), ([], 0))
            compare.assert_called_once()

    async def test_search_and_select_hit_without_reading_or_rendering_other_pages(self):
        with patch.object(file_vision, 'render_page') as render, \
             patch.object(file_vision, 'profile_page', wraps=file_vision.profile_page) as inspect, \
             patch.object(ai_capabilities, 'resolve_image_input', AsyncMock()) as check:
            self.assertEqual(search_pdf(self.file, ['8000'], 2), ([], 2))
            found, count = search_pdf(self.file, ['８０００', 'Rent'], 30)
            self.assertEqual((found, count), ([3, 1], 4))
            result = await self.read(pages=found, limit=1)
            self.assertEqual(result['page_count'], 4)
            self.assertEqual(result['pages'], [3])
            self.assertEqual(inspect.call_count, 1)
            self.assertEqual([row['locator'] for row in result['rows']], ['第 3 页'])
            self.assertIn('8 0 0 0', result['rows'][0]['chunk_text'])
            check.assert_not_awaited()
            render.assert_not_called()

    async def test_batches_keep_distinct_original_locators_and_stable_chunk_ids(self):
        first = await self.read(pages=[1, 3])
        second = await self.read(pages=[0, 3, 3, False, 17])
        self.assertEqual(second['pages'], [3])
        self.assertEqual(first['rows'][1], second['rows'][0])
        self.assertNotEqual(first['rows'][0]['chunk_index'], first['rows'][1]['chunk_index'])
        self.assertEqual((await self.read(limit=1))['pages'], [1])
        self.assertEqual((await self.read(pages=[]))['pages'], [])

    async def test_vision_budget_and_machine_transcription_labels(self):
        self.model = AsyncMock(return_value=('匿名金额', '', 'deepseek-flash'))
        result = await self.read(pages=[2, 4], visual_limit=1, ocr_pages=[2, 4])
        self.assertEqual(result['vision_pages'], [2])
        self.assertEqual(result['skipped'], [4])
        self.assertEqual(result['attempts'], 1)
        self.assertEqual(result['needs_ocr'], [])
        self.assertEqual(result['ocr_used'], [])
        self.assertEqual([row['vision'] for row in result['rows']], [False, True])
        self.assertIn('Caption', result['rows'][0]['chunk_text'])
        self.assertIn('待核对', result['rows'][1]['locator'])
        self.assertEqual(result['rows'][1]['relative_path'], self.source)
        self.model.assert_awaited_once()
        sent = self.model.await_args.args[1][-1]['content']
        self.assertIn('第 2 页', sent[0]['text'])
        self.assertEqual(sent[1]['type'], 'image_url')
        self.parse.assert_not_called()

    async def test_scrambled_scan_layer_is_not_submitted_as_native_evidence(self):
        broken = 'กഅஅకཀЖΔאឃᎡᄀᠠ' * 12
        self.model = AsyncMock(return_value=('原页可见文字', '', 'deepseek-flash'))
        with patch.object(file_vision, 'profile_page', return_value=(broken, False)), \
             patch.object(ai_capabilities, 'resolve_image_input', AsyncMock(return_value=True)):
            result = await self.read(pages=[2])
        self.assertEqual([r['chunk_text'] for r in result['rows']], ['原页可见文字'])
        self.assertEqual(result['vision_pages'], [2])
        self.assertTrue(any('乱码' in msg for msg in result['warnings']))
        self.parse.assert_not_called()

    async def test_inline_pdf_image_is_not_mistaken_for_an_empty_page(self):
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((20, 50), 'placeholder')
            stream = page.get_contents()[0]
            doc.update_stream(stream, b'q 400 0 0 400 5 5 cm BI /W 1 /H 1 /CS /RGB /BPC 8 ID \x00\x00\x00 EI Q')
            doc.save(self.file)
        with patch.object(ai_capabilities, 'resolve_image_input', AsyncMock(return_value=False)):
            result = await self.read()
        self.assertEqual(result['needs_ocr'], [1])
        self.assertEqual(result['skipped'], [])
        self.parse.assert_not_called()

    async def test_vision_failure_keeps_native_text_and_never_uses_cloud_ocr(self):
        self.model = AsyncMock(side_effect=HTTPException(502, '模拟服务失败'))
        result = await self.read(pages=[2], ocr_pages=[2])
        self.assertEqual(result['skipped'], [2])
        self.assertTrue(any('视觉识读失败' in note for note in result['warnings']))
        self.assertIn('Caption', result['rows'][0]['chunk_text'])
        self.assertEqual(result['needs_ocr'], [])
        self.parse.assert_not_called()

    async def test_text_model_keeps_native_and_submits_only_consented_page(self):
        with patch.object(ai_capabilities, 'resolve_image_input', AsyncMock(return_value=False)):
            pending = await self.read()
            self.assertEqual(pending['needs_ocr'], [2, 4])
            self.assertEqual(pending['attempts'], 0)
            self.assertEqual([row['locator'] for row in pending['rows']], ['第 1 页', '第 2 页', '第 3 页'])
            self.parse.assert_not_called()

            def fake_ocr(image_path, consent):
                self.assertTrue(consent)
                with Image.open(image_path) as image:
                    self.assertEqual(image.format, 'PNG')
                    self.assertEqual(image.n_frames, 1)
                    self.assertAlmostEqual(image.getpixel((50, 50)), 200, delta=2)
                return {'ocr_used': True, 'content': '扫描件文字'}

            self.parse = Mock(side_effect=fake_ocr)
            consented = await self.read(ocr_pages=[4, 5])
            self.parse.assert_called_once()
            self.assertFalse(self.parse.call_args.args[0].exists())
            self.assertEqual(consented['ocr_used'], [4])
            self.assertEqual(consented['needs_ocr'], [2])
            self.assertTrue(consented['rows'][-1]['ocr'])
            self.assertEqual(consented['rows'][-1]['locator'], '第 4 页（云端 OCR，待核对）')
            self.model.assert_not_awaited()

    async def test_single_photo_requires_consent_and_discloses_empty_ocr(self):
        self.file = self.file.with_suffix('.jpg')
        Image.new('RGB', (20, 20), 'white').save(self.file)
        with patch.object(ai_capabilities, 'resolve_image_input', AsyncMock(return_value=False)):
            self.assertEqual((await self.read(ocr_pages=[2]))['needs_ocr'], [1])
            self.parse = AsyncMock(return_value={'content': ''})
            result = await self.read(ocr_pages=[1])
            self.parse.assert_awaited_once()
            self.assertEqual(result['skipped'], [1])
            self.assertEqual(result['ocr_used'], [])
            self.assertTrue(result['warnings'])

    async def test_ocr_only_receives_oriented_photo_pixels(self):
        self.file = self.file.with_suffix('.jpg')
        exif = Image.Exif()
        exif[274], exif[315] = 6, 'private test author'
        Image.new('RGB', (30, 40), 'white').save(self.file, exif=exif, icc_profile=b'camera-profile')

        def receive(path, consent):
            with Image.open(path) as sent:
                self.assertEqual(sent.size, (40, 30))
                self.assertFalse(dict(sent.getexif()))
                self.assertNotIn('icc_profile', sent.info)
            return {'content': '匿名文字'}

        self.parse = Mock(side_effect=receive)
        with patch.object(ai_capabilities, 'resolve_image_input', AsyncMock(return_value=False)):
            self.assertEqual((await self.read(ocr_pages=[1]))['ocr_used'], [1])

    async def test_partial_ocr_is_not_a_completed_page(self):
        self.parse = Mock(return_value={'content': '片段', 'truncated': True})
        with patch.object(ai_capabilities, 'resolve_image_input', AsyncMock(return_value=False)):
            result = await self.read(pages=[2], ocr_pages=[2])
        self.assertEqual(result['skipped'], [2])
        self.assertEqual(result['ocr_used'], [])
        self.assertEqual([r['chunk_text'] for r in result['rows']], ['Caption'])

    async def test_interrupted_request_does_not_start_another_read(self):
        for status in (409, 429, 499):
            self.model = AsyncMock(side_effect=HTTPException(status, '测试中断'))
            with self.assertRaises(HTTPException) as raised:
                await self.read(pages=[2, 4])
            self.assertEqual(raised.exception.status_code, status)
            self.model.assert_awaited_once()

    def test_local_hint_reads_one_scan_in_document_order_without_caching(self):
        def recognize(data, width, height, *, language, timeout):
            self.assertEqual(language, 'chi_sim')
            self.assertLessEqual(timeout, 2)
            with Image.open(io.BytesIO(data)) as pixels:
                self.assertEqual(pixels.mode, 'L')
                self.assertEqual(pixels.size, (width, height))
                self.assertEqual((width, height), (900, 480))  # Header of the 300 × 400 page.
                self.assertAlmostEqual(pixels.getpixel((10, 10)), 200, delta=2)
            return [{'text': '匿名租赁合同'}, {'text': '租 金 总 额'}, {'text': '元' * 1500}]

        with patch('backend.case_source_preview._recognize_ocr_lines', side_effect=recognize) as local, \
             patch('backend.case_source_preview._local_ocr_lines') as cache, \
             patch('backend.case_page_reader._parse_ai_file') as cloud, \
             patch.object(file_vision, 'read_visual_pages') as vision:
            for page in (1, 3, 0, 5, False):
                self.assertEqual(local_scan_head(self.file, page), '')
            local.assert_not_called()
            clue = local_scan_head(self.file, 4)
            self.assertTrue(''.join(clue.split()).startswith('匿名租赁合同租金总额'))
            self.assertLessEqual(len(clue), 1200)
            local.assert_called_once()
            cache.assert_not_called()
            cloud.assert_not_called()
            vision.assert_not_called()

    def test_photo_hint_never_starts_swift_or_waits_for_an_unavailable_helper(self):
        from subprocess import TimeoutExpired
        photo = self.file.with_suffix('.jpg')
        Image.new('RGB', (2300, 2000), 'white').save(photo)
        with patch('backend.native_helpers.macos_helper', return_value=None), \
             patch('backend.case_source_preview.shutil.which', side_effect=lambda tool: '/fake/' + tool), \
             patch('backend.case_source_preview.subprocess.run', side_effect=TimeoutExpired('fake', 1)) as run:
            self.assertEqual(local_scan_head(photo), '')
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][0], '/fake/tesseract')
            self.assertLessEqual(run.call_args.kwargs['timeout'], 2)
            with Image.open(io.BytesIO(run.call_args.kwargs['input'])) as image:
                self.assertLessEqual(max(image.size), 1600)
            self.assertEqual(local_scan_head(photo, 2), '')
            self.assertEqual(local_scan_head(self.file.with_suffix('.bad')), '')
            self.file.write_bytes(b'not a pdf')
            self.assertEqual(local_scan_head(self.file), '')
            run.assert_called_once()

    def test_local_hint_uses_available_prebuilt_helper_and_skips_compilation(self):
        from types import SimpleNamespace
        response = SimpleNamespace(stdout=b'{"items":['
                                   b'{"text":"second","x":0,"y":0.7,"width":1,"height":0.1},'
                                   b'{"text":"first","x":0,"y":0.1,"width":1,"height":0.1}]}')
        with patch('backend.native_helpers.macos_helper', return_value='/fake/vision') as helper, \
             patch('backend.case_source_preview.os.access', return_value=False), \
             patch('backend.case_source_preview.shutil.which',
                   side_effect=lambda tool: '/fake/swift' if tool == 'swift' else None), \
             patch('backend.case_source_preview.subprocess.run', return_value=response) as run:
            self.assertEqual(local_scan_head(self.file, 2), 'first\nsecond')
            self.assertEqual(run.call_args.args[0], ['/fake/vision'])
            self.assertLessEqual(run.call_args.kwargs['timeout'], 2)
            helper.return_value = None
            self.assertEqual(local_scan_head(self.file, 2), '')
            run.assert_called_once()
