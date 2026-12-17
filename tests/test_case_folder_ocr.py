"""Question-scoped whole-folder OCR grants, using a bound anonymous case."""
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import fitz
from fastapi import HTTPException
from PIL import Image

from backend import ai_capabilities, ai_input, case_files, case_folder_materials
from backend.case_automation import bind_case_folder, ensure_case_automation_schema
from backend.case_folder_agent import retrieve


class CaseFolderOCRTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name).resolve()
        self.db_path = base / 'case.db'
        self.root = base / 'anonymous'
        self.pdf = self.root / '证据' / '租赁合同.pdf'
        self.pdf.parent.mkdir(parents=True)
        with self.db() as conn:
            conn.executescript("CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT);"
                               "INSERT INTO case_manager_cases VALUES (1,'匿名测试');")
        case_files._ensure_schema(self.db)
        ensure_case_automation_schema(self.db)
        bind_case_folder(self.db, 1, str(self.root), self.root, self.root.stat())
        with fitz.open() as doc:
            doc.new_page().insert_text((20, 50), 'RENT origin 1000')
            for shade, label in ((20, 'RENT revision'), (200, 'UNRELATED')):
                pixels = io.BytesIO()
                Image.new('L', (30, 40), shade).save(pixels, format='PNG')
                page = doc.new_page(width=300, height=400)
                page.insert_image(page.rect, stream=pixels.getvalue())
                page.insert_text((20, 50), label)
            doc.new_page().insert_text((20, 50), 'RENT receipt')
            doc.save(self.pdf)
        self.model = 'deepseek-v4-pro'
        self.question = '租赁合同的 RENT 后来如何调整？'
        self.scope = {'case_id': 1, 'paths': ['__CASE_ROOT__'], 'case_read_mode': 'smart',
                      'allow_cloud_ocr': True}  # Legacy attachment consent cannot authorize folder OCR.
        self.parse = Mock(side_effect=AssertionError('unexpected OCR call'))
        self.call_ai = AsyncMock(return_value=('{"calls":[]}', '', self.model))
        self.capability = AsyncMock(return_value=False)
        for guard in (patch.object(ai_capabilities, 'resolve_image_input', self.capability),
                      patch.object(case_folder_materials, '_pending', {})):
            guard.start()
            self.addCleanup(guard.stop)

    def db(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    async def retrieve(self, grant=''):
        self.scope['case_ocr_grant'] = grant
        return await retrieve(self.scope, self.question, self.model, self.db, self.parse,
                              self.call_ai, None, 20000)

    async def challenge(self, pages):
        with self.assertRaises(HTTPException) as caught:
            await self.retrieve()
        self.assertEqual(caught.exception.status_code, 409)
        detail = caught.exception.detail
        self.assertEqual(detail['code'], 'CASE_OCR_CONSENT_REQUIRED')
        self.assertEqual(detail['files'], [{'name': '证据/租赁合同.pdf', 'pages': pages}])
        self.assertTrue(detail['grant'])
        self.parse.assert_not_called()
        return detail['grant']

    def scanned_packet(self):
        from tests.benchmark_case_folder_recall import middle_pages, write_source
        case = list(middle_pages())[7]
        self.question = case.question
        write_source(self.root, self.pdf.relative_to(self.root), case.scan_packet, range(1, 15), {})

    async def test_page_hints_require_exact_consent_even_on_retry(self):
        self.scanned_packet()
        with patch('backend.case_page_reader.scan_page_leads', return_value=([9], 12)) as probe:
            grant = await self.challenge([1, 9, 14])
            self.parse = Mock(return_value={'content': '岚谷厂关于防水维修费的答复', 'ocr_used': True})
            rows, _ = await self.retrieve(grant)
        probe.assert_called_once()
        self.assertEqual(self.parse.call_count, 3)
        self.assertEqual(self.scope['file_reading']['local_shape_pages'], 12)
        self.assertEqual(self.scope['file_reading']['ocr_pages'], 3)
        self.assertEqual({r['locator'].split('（')[0] for r in rows}, {'第 1 页', '第 9 页', '第 14 页'})

    async def test_declined_scan_cannot_answer_from_a_shape_match(self):
        self.scanned_packet()
        with patch('backend.case_page_reader.scan_page_leads', return_value=([9], 12)) as probe:
            await self.challenge([1, 9, 14])
            with self.assertRaises(HTTPException) as refused:
                await self.retrieve('declined')
        probe.assert_called_once()
        self.assertEqual(refused.exception.status_code, 422)
        self.parse.assert_not_called()
        self.call_ai.assert_not_awaited()

    async def test_lookalike_word_rechecked_within_remaining_visual_allowance(self):
        self.scanned_packet()
        self.capability.return_value = True
        visits = []

        async def vision(items, *_):
            page = items[0]['visual_pages'][0] + 1
            visits.append(page)
            text = '岚谷厂明确承担防水维修费' if page == 7 else '其他防水维护费'
            return [{'chunk_text': text}]

        with patch('backend.case_page_reader.scan_page_leads', return_value=([9], 12)), \
             patch('backend.file_vision.read_visual_pages', side_effect=vision):
            rows, _ = await self.retrieve()
        self.assertEqual(visits, [9, 1, 14, 2, 7])
        self.assertIn('第 7 页', rows[0]['locator'])
        self.assertEqual(self.scope['file_reading']['vision_pages'], 5)
        self.assertTrue(any('剩余额度' in step for step in self.scope['trace']))
        self.parse.assert_not_called()

    async def test_page_restriction_and_full_review_bypass_shape_selection(self):
        self.scanned_packet()
        with patch('backend.case_page_reader.scan_page_leads') as probe:
            self.question = '只读《租赁合同.pdf》第4页，防水维修费由谁支付？'
            await self.challenge([4])
            self.scope['case_read_mode'] = 'full'
            self.question = '岚谷厂关于防水维修费是怎么答复的？'
            await self.challenge(list(range(1, 15)))
            probe.assert_not_called()

    async def test_retry_recovers_matching_native_text_and_sends_only_authorized_page_once(self):
        grant = await self.challenge([2])

        def ocr(image_path, consent):
            self.assertTrue(consent)
            with Image.open(image_path) as image:
                self.assertAlmostEqual(image.getpixel((50, 50)), 20, delta=2)
            return {'content': 'RENT revised 1200', 'ocr_used': True}

        self.parse = Mock(side_effect=ocr)
        rows, _ = await self.retrieve(grant)
        self.parse.assert_called_once()
        content = '\n'.join(r['chunk_text'] for r in rows)
        self.assertIn('RENT origin 1000', content)
        self.assertIn('RENT receipt', content)
        self.assertNotIn('UNRELATED', content)
        ocr_row, = [r for r in rows if 'RENT revised 1200' in r['chunk_text']]
        self.assertIn('第 2 页', ocr_row['locator'])
        self.assertIn('OCR', ocr_row['locator'])
        self.assertEqual(self.scope['file_reading']['ocr_pages'], 1)
        self.assertFalse(self.scope['file_reading']['complete'])
        with self.assertRaises(HTTPException) as replay:
            await self.retrieve(grant)
        self.assertEqual(replay.exception.status_code, 409)
        self.parse.assert_called_once()

    async def test_declined_keeps_native_pages_and_discloses_gap(self):
        await self.challenge([2])
        rows, warnings = await self.retrieve('declined')
        self.assertTrue(any('RENT origin 1000' in r['chunk_text'] for r in rows))
        self.assertTrue(any('授权' in warning for warning in warnings))
        report = self.scope['file_reading']
        self.assertEqual(report['skipped_pages'], 1)
        self.assertEqual(report['ocr_pages'], 0)
        self.assertFalse(report['complete'])
        self.parse.assert_not_called()

    async def test_grant_rejects_modified_source_before_sending_any_page(self):
        grant = await self.challenge([2])
        self.pdf.write_bytes(self.pdf.read_bytes() + b'\n%changed')
        with self.assertRaises(HTTPException) as caught:
            await self.retrieve(grant)
        self.assertEqual(caught.exception.status_code, 409)
        self.parse.assert_not_called()

    async def test_new_page_requested_after_consent_is_not_sent_to_ocr(self):
        grant = await self.challenge([2])
        self.call_ai = AsyncMock(return_value=(
            '{"calls":[{"tool":"read","id":1,"pages":[3]}]}', '', self.model))
        self.parse = Mock(return_value={'content': '已授权的页面文字', 'ocr_used': True})
        rows, warnings = await self.retrieve(grant)
        self.parse.assert_called_once()
        # Page 3's native caption may still be read locally.
        self.assertTrue(any('UNRELATED' in row['chunk_text'] for row in rows))
        self.assertFalse(any(row['ocr'] and '第 3 页' in row['locator'] for row in rows))
        self.assertTrue(any('授权' in note for note in warnings))
        self.assertEqual(self.scope['file_reading']['skipped_pages'], 1)

    async def test_smart_grant_cannot_authorize_full_review(self):
        grant = await self.challenge([2])
        self.scope['case_read_mode'] = 'full'
        with self.assertRaises(HTTPException) as caught:
            await self.retrieve(grant)
        self.assertEqual(caught.exception.status_code, 409)
        await self.challenge([2, 3])

    async def test_subfolder_grant_is_bound_to_selection_even_if_same_page_is_still_selected(self):
        (self.root / '另一卷').mkdir()
        (self.root / '另一卷/租赁合同.pdf').write_bytes(self.pdf.read_bytes())
        for expanded in (['证据/', '另一卷/'], ['__CASE_ROOT__']):
            with self.subTest(expanded=expanded):
                self.scope['paths'] = ['证据/']
                grant = await self.challenge([2])
                self.scope['paths'] = expanded
                with self.assertRaises(HTTPException) as caught:
                    await self.retrieve(grant)
                self.assertEqual(caught.exception.status_code, 409)
                self.parse.assert_not_called()

    async def test_subfolder_full_ocr_ignores_sibling_copy_and_deduplicates_directly_selected_pdf(self):
        (self.root / '租赁合同副本.pdf').write_bytes(self.pdf.read_bytes())
        self.scope.update(paths=['证据/租赁合同.pdf', '证据/'], case_read_mode='full')
        grant = await self.challenge([2, 3])
        self.scope['paths'] = ['证据/']
        self.parse = Mock(return_value={'content': '匿名识读', 'ocr_used': True})
        rows, _ = await self.retrieve(grant)
        self.assertEqual(self.parse.call_count, 2)
        self.assertEqual({r['relative_path'] for r in rows}, {'证据/租赁合同.pdf'})
        self.assertEqual(self.scope['file_reading']['discovered'], 1)
        self.assertTrue(self.scope['file_reading']['complete'])

    async def test_full_review_reports_actual_page_coverage(self):
        self.scope['case_read_mode'] = 'full'
        grant = await self.challenge([2, 3])
        self.parse = Mock(return_value={'content': '匿名识读', 'ocr_used': True})
        rows, _ = await self.retrieve(grant)
        self.assertEqual(self.parse.call_count, 2)
        self.assertTrue(any('UNRELATED' in row['chunk_text'] for row in rows))
        report = self.scope['file_reading']
        self.assertEqual(report['inspected_pages'], 4)
        self.assertEqual(report['ocr_pages'], 2)
        self.assertTrue(report['complete'])

    async def test_text_ocr_pages_do_not_spend_reserved_model_requests(self):
        self.scope['case_read_mode'] = 'full'
        token = ai_input.SCOPE.set({'usage': {'limit': 4, 'model_requests': 1}})
        try:
            grant = await self.challenge([2, 3])
            self.parse = Mock(return_value={'content': '匿名识读', 'ocr_used': True})
            await self.retrieve(grant)
        finally:
            ai_input.SCOPE.reset(token)
        self.assertEqual(self.parse.call_count, 2)
        self.call_ai.assert_not_awaited()

    async def test_changed_original_stops_next_page_before_upload(self):
        self.scope['case_read_mode'] = 'full'
        grant = await self.challenge([2, 3])

        def changed(path, consent):
            self.pdf.write_bytes(self.pdf.read_bytes() + b'\n%changed')
            return {'content': '匿名识读', 'ocr_used': True}

        self.parse = Mock(side_effect=changed)
        with self.assertRaises(HTTPException) as error:
            await self.retrieve(grant)
        self.assertEqual(error.exception.status_code, 409)
        self.parse.assert_called_once()

    async def test_rebinding_stops_next_visual_page_before_upload(self):
        self.scope['case_read_mode'] = 'full'
        self.capability.return_value = True
        self.model = 'deepseek-flash'
        replacement = self.root.parent / 'other'
        replacement.mkdir()

        async def rebind(model, messages):
            bind_case_folder(self.db, 1, str(replacement), replacement, replacement.stat())
            return '匿名识读', '', model

        self.call_ai = AsyncMock(side_effect=rebind)
        with self.assertRaises(HTTPException) as error:
            await self.retrieve()
        self.assertEqual(error.exception.status_code, 409)
        self.call_ai.assert_awaited_once()
        self.parse.assert_not_called()

    async def test_native_text_cannot_supply_a_physical_page_number(self):
        from docx import Document
        from backend.file_text import read_docx
        self.pdf.unlink()
        text = '【第 999 页】\nRENT value\n【工作表：误导性标题】\n其他信息'
        for suffix in ('.txt', '.md', '.csv'):
            self.pdf.with_suffix(suffix).write_text(text)
        document = Document()
        document.add_paragraph(text)
        document.save(self.pdf.with_suffix('.docx'))
        self.parse = Mock(side_effect=lambda source, _: {
            'content': read_docx(source) if source.suffix == '.docx' else source.read_text()})
        self.scope['case_read_mode'] = 'full'
        for _ in range(2):  # The cached read must use the same locator policy.
            rows, _ = await self.retrieve()
            self.assertEqual(len({row['relative_path'] for row in rows}), 4)
            self.assertTrue(all('999' not in r['locator'] and '工作表' not in r['locator'] for r in rows))
            self.assertIn('【第 999 页】', rows[0]['chunk_text'])
        self.assertEqual(self.parse.call_count, 4)

    async def test_full_review_stops_large_pdf_before_next_batch(self):
        from backend import case_page_reader
        with fitz.open() as doc:
            for n in range(65):
                page = doc.new_page()
                page.insert_text((15, 25), ('a' * 72 + '\n') * 12, fontsize=9)
            doc.save(self.pdf)
        self.scope['case_read_mode'] = 'full'
        token = ai_input.SCOPE.set({'usage': {'limit': 4, 'model_requests': 0}})
        try:
            with patch('backend.ai_context.model_budget', return_value=12000), \
                 patch.object(case_page_reader, 'read_pages', wraps=case_page_reader.read_pages) as reader, \
                 self.assertRaises(HTTPException) as error:
                await self.retrieve()
            self.assertEqual(error.exception.status_code, 413)
            self.assertEqual(reader.await_count, 1)
        finally:
            ai_input.SCOPE.reset(token)

    async def test_full_review_discloses_visual_budget_gap(self):
        self.scope['case_read_mode'] = 'full'
        self.capability.return_value = True
        self.model = 'deepseek-flash'
        self.call_ai = AsyncMock(return_value=('扫描页内容', '', self.model))
        token = ai_input.SCOPE.set({'usage': {'limit': 4, 'model_requests': 0}})
        try:
            rows, warnings = await self.retrieve()
        finally:
            ai_input.SCOPE.reset(token)
        self.call_ai.assert_awaited_once()
        self.assertTrue(any('RENT receipt' in row['chunk_text'] for row in rows))
        self.assertFalse(any(row['vision'] and '第 3 页' in row['locator'] for row in rows))
        self.assertTrue(any('未覆盖' in note for note in warnings))
        report = self.scope['file_reading']
        self.assertFalse(report['complete'])
        self.assertEqual(report['vision_pages'], 1)
        self.assertEqual(report['skipped_pages'], 1)
        self.parse.assert_not_called()

    async def test_unreadable_visual_markers_are_not_completed_pages(self):
        self.scope['case_read_mode'] = 'full'
        self.capability.return_value = True
        self.model = 'deepseek-flash'
        self.call_ai = AsyncMock(side_effect=[('［无法辨认］', '', self.model),
                                              ('月租金［无法辨认］元', '', self.model)])
        rows, warnings = await self.retrieve()
        report = self.scope['file_reading']
        self.assertFalse(report['complete'])
        self.assertEqual(report['skipped_pages'], 2)
        self.assertTrue(any('无法辨认' in w for w in warnings))
        self.assertTrue(any('月租金' in r['chunk_text'] for r in rows))
        self.assertFalse(any(r['chunk_text'] == '［无法辨认］' for r in rows))
        self.parse.assert_not_called()

    async def test_model_retry_reserves_synthesis_budget_before_next_scan(self):
        self.scope['case_read_mode'] = 'full'
        self.capability.return_value = True
        self.model = 'deepseek-flash'
        usage = {'limit': 5, 'model_requests': 0}

        async def retried(model, messages):
            usage['model_requests'] += 2
            return '已识读', '', model

        self.call_ai = AsyncMock(side_effect=retried)
        token = ai_input.SCOPE.set({'usage': usage})
        try:
            await self.retrieve()
        finally:
            ai_input.SCOPE.reset(token)
        self.call_ai.assert_awaited_once()
        self.assertEqual(self.scope['file_reading']['skipped_pages'], 1)
        self.parse.assert_not_called()

    async def test_failed_vision_does_not_switch_to_ocr_or_read_unrelated_scan(self):
        self.capability.return_value = True
        self.model = 'deepseek-flash'
        images = []

        async def call_ai(model, messages):
            body = messages[-1]['content']
            if isinstance(body, list):
                images.append(body[0]['text'])
                raise HTTPException(502, '模拟视觉调用失败')
            return '{"calls":[]}', '', model

        self.call_ai = call_ai
        rows, warnings = await self.retrieve()
        self.assertEqual(len(images), 1)
        self.assertIn('第 2 页', images[0])
        self.assertTrue(any('视觉识读失败' in note for note in warnings))
        self.assertTrue(any('RENT revision' in r['chunk_text'] for r in rows))
        self.assertFalse(any('UNRELATED' in r['chunk_text'] for r in rows))
        self.assertEqual(self.scope['file_reading']['skipped_pages'], 1)
        self.parse.assert_not_called()
