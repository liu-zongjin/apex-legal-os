"""The anonymous workbench preview must never invoke a real model."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend import case_files
from scripts.case_workflow_preview import create_preview_app


class WorkflowPreviewFileAskTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='stella-preview-ask-test-')
        self.root = Path(self.temporary.name)
        self.provider = AsyncMock(side_effect=AssertionError('preview contacted a real model'))
        self.provider_patch = patch('backend.ai_client.call_ai_with_fallback', new=self.provider)
        self.provider_patch.start()
        self.attachments_patch = patch.object(case_files, '_AI_ATTACHMENT_ROOT', self.root / 'attachments')
        self.attachments_patch.start()
        self.app = create_preview_app(self.root / 'runtime')
        self.client = TestClient(self.app, raise_server_exceptions=False)

    def tearDown(self):
        self.attachments_patch.stop()
        self.provider_patch.stop()
        self.temporary.cleanup()

    def test_case_file_question_uses_only_fixture_services(self):
        response = self.client.post('/api/case-manager/cases/1/local-files/ask', data={
            'question': '比较合同价款和付款时间', 'paths': json.dumps(['03_草稿.txt']),
            'model': 'deepseek-flash', 'memory_enabled': 'false',
        })
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertIn('匿名演示', payload['answer'])
        self.assertEqual(payload['sources'][0]['title'], '03_草稿.txt')
        self.assertEqual(payload['cited_sources'][0]['title'], '03_草稿.txt')
        self.provider.assert_not_awaited()

    def test_uploaded_file_question_uses_only_fixture_services(self):
        prepared = self.client.post('/api/ai-ask/local-files/prepare',
                                    files=[('files', ('匿名.txt', '匿名材料'.encode(), 'text/plain'))])
        self.assertEqual(prepared.status_code, 200, prepared.text)
        response = self.client.post('/api/ai-ask/local-files/ask', data={
            'question': '比较合同价款和付款时间', 'session_id': prepared.json()['session_id'],
            'model': 'deepseek-flash', 'memory_enabled': 'false',
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('匿名演示', response.json()['answer'])
        self.assertEqual(response.json()['sources'][0]['title'], '匿名.txt')
        self.provider.assert_not_awaited()
