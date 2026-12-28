"""Exercise the backend's legacy Word document loader."""
import asyncio
import os
from pathlib import Path
from struct import pack_into
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from docx import Document
from backend import main, national_law_documents, task_legacy_doc


class LegacySampleTypographyTests(unittest.TestCase):
    def read(self, bits, *, flags=0, count=164, offset=40, size=616, truncate=False):
        word = bytearray(154 + 164 * 8)
        word[:2] = b"\xec\xa5"
        for position, value in [(10, flags), (32, 14), (62, 22), (152, count)]:
            pack_into("<H", word, position, value)
        pack_into("<II", word, 402, offset, size)
        table = bytearray(656)
        table[130] = bits
        streams = {"WordDocument": bytes(word[:400] if truncate else word),
                   "1Table" if flags & 512 else "0Table": bytes(table)}
        with patch("xlrd.compdoc.CompDoc") as parser:
            parser.return_value.get_named_stream.side_effect = streams.get
            return task_legacy_doc.doc_typography(bytes.fromhex("d0cf11e0a1b11ae1"))

    def test_recovers_original_spacing_from_either_table_stream(self):
        for bits, mode in enumerate(("doNotCompress", "compressPunctuation",
                                     "compressPunctuationAndJapaneseKana")):
            self.assertEqual(self.read(bits * 2, count=93, size=500),
                             {"compression": mode, "noPunctuationKerning": True})
            self.assertEqual(self.read(0xf9 | (bits * 2), flags=0x0200),
                             {"compression": mode, "noPunctuationKerning": False})

    def test_unknown_or_truncated_settings_leave_converter_defaults_intact(self):
        self.assertEqual(task_legacy_doc.doc_typography(b"not a sample"), {})
        self.assertEqual(self.read(6), {})
        for invalid in ({"flags": 0x0100}, {"count": 31}, {"offset": 41}, {"size": 90},
                        {"truncate": True}, {"count": 93}):
            self.assertEqual(self.read(2, **invalid), {})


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
