"""Exercise the backend's legacy Word document loader."""
import asyncio
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from docx import Document
from backend import main, national_law_documents


class LegacyWordConverterTests(unittest.TestCase):
    def exercise(self, platform):
        calls = []
        content = '匿名官方法规转换测试，验证使用随包程序并保留用户资料。'
        def convert(command, **kwargs):
            calls.append(command)
            if platform == 'win32':
                self.assertEqual(command[0], r'C:\Stella\converter\program\soffice.com')
                self.assertTrue(any(arg.startswith('-env:UserInstallation=file:') for arg in command))
                output = Path(command[command.index('--outdir') + 1]) / 'official.docx'
            else:
                self.assertEqual(command[0], 'textutil')
                output = Path(command[command.index('-output') + 1])
            document = Document()
            document.add_paragraph(content)
            document.save(output)
            return subprocess.CompletedProcess(command, 0, stdout='', stderr='')
        def parse(path, preserve_source_format=False):
            self.assertTrue(preserve_source_format)
            return {'content': ''.join(p.text for p in Document(path).paragraphs)}
        raw = bytes.fromhex('d0cf11e0a1b11ae1') + b'anonymous legacy file'
        converter = SimpleNamespace(run=convert, SubprocessError=subprocess.SubprocessError)
        with patch.dict(os.environ, {'LEGAL_KB_SOFFICE': r'C:\Stella\converter\program\soffice.com'}), \
             patch.object(national_law_documents, 'sys', SimpleNamespace(platform=platform)), \
             patch.object(national_law_documents, 'subprocess', converter), \
             patch.object(national_law_documents, 'download_national_law_docx', AsyncMock(return_value=raw)), \
             patch.object(national_law_documents, 'parse_docx', parse):
            detail, result, digest = asyncio.run(national_law_documents.load_official_law_document(
                'anonymous', {'title': '匿名测试'}, compute_hash=main.compute_hash,
            ))
        self.assertEqual(result, content)
        self.assertEqual(detail['title'], '匿名测试')
        self.assertEqual(digest, main.compute_hash(content))
        self.assertEqual(len(calls), 1)

    def test_windows_uses_bundled_converter_without_global_office(self):
        self.exercise('win32')

    def test_mac_keeps_builtin_textutil_first(self):
        self.exercise('darwin')


if __name__ == '__main__':
    unittest.main()
