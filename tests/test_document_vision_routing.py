"""Document and calculator recognition routing with temporary, anonymous inputs."""
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import fitz
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from PIL import Image

from backend import ai_capabilities, main, ocr_service


NATIVE = 'Readable native paragraph with contractual details, including the original date and payment terms.'
VISUAL = 'Recognized scan paragraph with sufficient material about the original agreement and its payment.'
OCR = 'Cloud result from the selected text-only PDF pathway.'


class DocumentVisionRoutingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        image = io.BytesIO()
        Image.new('RGB', (48, 48), 'white').save(image, format='PNG')
        self.image = image.getvalue()

    def pdf(self, scan=True):
        path = self.root / 'anonymous.pdf'
        with fitz.open() as document:
            page = document.new_page()
            page.insert_text((26, 28), 'Anonymous Contract')
            page.insert_text((26, 52), NATIVE)
            if scan:
                page = document.new_page()
                page.insert_image(page.rect, stream=self.image)
            document.save(path)
        return path

    def test_native_pdf_uses_neither_provider(self):
        capability = AsyncMock(side_effect=AssertionError('native PDF needs no capability discovery'))
        with patch.object(ai_capabilities, 'resolve_image_input', capability), patch.object(main, '_ocr_page_image') as cloud:
            result = main.parse_pdf(str(self.pdf(scan=False)))
        self.assertIn(NATIVE, result['content'])
        self.assertEqual(result['page_count'], 1)
        self.assertFalse(result['vision_used'])
        self.assertFalse(result['ocr_used'])
        capability.assert_not_called()
        cloud.assert_not_called()

    def test_mixed_pdf_reads_only_original_scan_page_with_visual_model(self):
        case_model = 'fixture-vision'
        visual = AsyncMock(return_value=(VISUAL, '', case_model))
        with patch.object(ai_capabilities, 'document_model', return_value=case_model), patch.object(
            ai_capabilities, 'resolve_image_input', new=AsyncMock(return_value=True)
        ), patch.object(main, '_case_file_call_ai', visual), patch.object(main, '_ocr_page_image') as cloud:
            result = main.parse_pdf(str(self.pdf()))
        self.assertEqual(result['page_count'], 2)
        self.assertIn(NATIVE, result['content'])
        self.assertIn(VISUAL, result['content'])
        self.assertTrue(result['vision_used'])
        self.assertFalse(result['ocr_used'])
        self.assertEqual(visual.await_count, 1)
        requested, messages = visual.await_args.args
        self.assertEqual(requested, case_model)
        self.assertIn('第 2 页', messages[-1]['content'][0]['text'])
        self.assertTrue(messages[-1]['content'][1]['image_url']['url'].startswith('data:image/jpeg;base64,'))
        cloud.assert_not_called()

    def test_failed_pdf_vision_does_not_fall_back_to_cloud_ocr(self):
        with patch.object(ai_capabilities, 'resolve_image_input', new=AsyncMock(return_value=True)), patch.object(
            main, '_case_file_call_ai', new=AsyncMock(side_effect=HTTPException(502, 'fixture provider failure'))
        ), patch.object(main, '_ocr_page_image') as cloud:
            with self.assertRaises(HTTPException) as error:
                main.parse_pdf(str(self.pdf()))
        self.assertEqual(error.exception.status_code, 502)
        self.assertIn('PDF 原页', error.exception.detail)
        cloud.assert_not_called()

    def test_scan_only_import_keeps_a_single_readable_line(self):
        path = self.root / 'only-scan.pdf'
        with fitz.open() as document:
            page = document.new_page()
            page.insert_image(page.rect, stream=self.image)
            document.save(path)
        with patch.object(ai_capabilities, 'document_model', return_value='vision'), patch.object(
            ai_capabilities, 'resolve_image_input', new=AsyncMock(return_value=True)
        ), patch.object(main, '_case_file_call_ai', new=AsyncMock(return_value=(VISUAL, '', 'vision'))), patch.object(
            main, '_ocr_page_image'
        ) as cloud:
            result = main.parse_pdf(str(path))
        self.assertIn(VISUAL, result['content'])
        self.assertEqual(result['page_count'], 1)
        self.assertTrue(result['vision_used'])
        cloud.assert_not_called()

    def test_text_only_pdf_uses_cloud_ocr_for_scanned_page_only(self):
        with patch.object(ai_capabilities, 'resolve_image_input', new=AsyncMock(return_value=False)), patch.object(
            main, '_ocr_page_image', return_value=OCR
        ) as cloud, patch.object(main, '_case_file_call_ai', new=AsyncMock()) as visual:
            result = main.parse_pdf(str(self.pdf()))
        self.assertEqual(result['page_count'], 2)
        self.assertIn(NATIVE, result['content'])
        self.assertIn(OCR, result['content'])
        self.assertTrue(result['ocr_used'])
        self.assertFalse(result['vision_used'])
        self.assertEqual(cloud.call_count, 1)
        self.assertEqual(cloud.call_args.kwargs['filename'], 'page_2.png')
        visual.assert_not_called()

    def calculator(self):
        app = FastAPI()
        app.add_api_route('/image', main.recognize_interest_image, methods=['POST'])
        app.add_api_route('/parameters', main.recognize_interest_parameters, methods=['POST'])
        return TestClient(app)

    def test_calculator_image_uses_the_configured_interest_model(self):
        model = 'doubao:doubao-seed-2-1-pro-260915'
        visual = AsyncMock(return_value=(VISUAL, '', model))
        with patch.object(main.ai_config_module, 'effective_purpose_model', return_value=model) as purpose, patch.object(
            ai_capabilities, 'resolve_image_input', new=AsyncMock(return_value=True)
        ) as capability, patch.object(main, '_case_file_call_ai', visual), patch.object(ocr_service, 'recognize') as cloud:
            result = self.calculator().post('/image', content=self.image)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json(), {'text': VISUAL, 'vision_used': True, 'ocr_used': False})
        purpose.assert_called_once_with('interest_parameters')
        capability.assert_awaited_once_with(model)
        self.assertEqual(visual.await_args.args[0], model)
        cloud.assert_not_called()
        extraction = AsyncMock(return_value=({'choices': [{'message': {'content': '{}'}}]}, model))
        with patch.object(main.ai_config_module, 'effective_purpose_model', return_value=model), patch.object(
            main.ai_client_module, 'call_ai_with_fallback', extraction
        ):
            parameters = self.calculator().post('/parameters', json={'text': VISUAL})
        self.assertEqual(parameters.status_code, 200, parameters.text)
        self.assertEqual(extraction.await_args.args[0], model)

    def test_calculator_failed_vision_does_not_use_cloud_ocr(self):
        with patch.object(ai_capabilities, 'resolve_image_input', new=AsyncMock(return_value=True)), patch.object(
            main, '_case_file_call_ai', new=AsyncMock(side_effect=RuntimeError('fixture visual failure'))
        ), patch.object(ocr_service, 'recognize') as cloud:
            result = self.calculator().post('/image', content=self.image)
        self.assertEqual(result.status_code, 502)
        self.assertIn('所选模型', result.json()['detail'])
        cloud.assert_not_called()

    def test_calculator_text_only_model_keeps_configured_cloud_ocr_path(self):
        with patch.object(ai_capabilities, 'resolve_image_input', new=AsyncMock(return_value=False)), patch.object(
            ocr_service, 'recognize', return_value=OCR
        ) as cloud, patch.object(main, '_case_file_call_ai', new=AsyncMock()) as visual:
            result = self.calculator().post('/image', content=self.image)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json(), {'text': OCR, 'vision_used': False, 'ocr_used': True})
        visual.assert_not_called()
        self.assertEqual(cloud.call_args.kwargs['retry_count'], 1)
