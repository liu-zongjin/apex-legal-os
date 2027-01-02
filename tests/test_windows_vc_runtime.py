import hashlib
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts.windows import source_vc_runtime as vc


class WindowsRecognitionRuntimeTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(tmp)
        self.directory = root / 'Lib/site-packages/onnxruntime/capi'
        self.directory.mkdir(parents=True)
        self.enterContext(patch.object(vc.sys, 'prefix', tmp))
        self.files = {name: name.encode() for name in vc.MEMBERS}
        pins = {name: (len(data), hashlib.sha256(data).hexdigest()) for name, data in self.files.items()}
        self.enterContext(patch.object(vc, 'MEMBERS', pins))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            for name, data in self.files.items():
                z.writestr('msvc_runtime-14.51.36231.data/data/' + name, data)
            z.writestr('../other.exe', b'never extract')
            z.writestr('msvc_runtime-14.51.36231.data/data/Scripts/msvcp140.dll', b'unwanted')
        self.archive = root / 'download'
        self.archive.write_bytes(buf.getvalue())
        self.enterContext(patch.object(vc, 'SIZE', len(buf.getvalue())))
        self.enterContext(patch.object(vc, 'DIGEST', hashlib.sha256(buf.getvalue()).hexdigest()))
        self.download = self.enterContext(patch.object(vc.source_download, 'download', return_value=self.archive))
        self.verify = self.enterContext(patch.object(vc.subprocess, 'run'))
        self.load = self.enterContext(patch.object(vc, '_probe', return_value='1.19.2'))
        self.events = []

    def test_healthy_system_and_read_only_probe_do_not_download(self):
        self.assertIn('1.19.2', vc.ensure(True, self.events.append))
        self.load.return_value = None
        with self.assertRaisesRegex(vc.RepairError, '检查并修复'):
            vc.ensure(False, self.events.append)
        self.download.assert_not_called()
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_missing_libraries_repaired_once_then_verified_in_new_process(self):
        self.load.side_effect = [None, '1.19.2', '1.19.2']
        for _ in range(2):
            self.assertIn('1.19.2', vc.ensure(True, self.events.append))
        self.assertEqual(self.load.call_count, 3)
        self.download.assert_called_once()
        self.verify.assert_called_once()
        self.assertIn('--verify-msvc', self.verify.call_args.args[0])
        self.assertTrue(self.verify.call_args.kwargs['check'])
        self.assertEqual({p.name:p.read_bytes() for p in self.directory.iterdir()}, self.files)
        self.assertFalse((self.directory/'other.exe').exists())
        self.assertEqual(len(self.events), 1)

    def test_failed_signature_leaves_existing_file_and_writes_nothing(self):
        file = self.directory/'msvcp140.dll'
        file.write_bytes(self.files[file.name])
        self.verify.side_effect = subprocess.CalledProcessError(1, 'verify')
        with self.assertRaisesRegex(vc.RepairError, '验证'):
            vc.ensure(True, self.events.append)
        self.assertEqual(list(self.directory.iterdir()), [file])
        self.assertEqual(file.read_bytes(), self.files[file.name])
        self.load.assert_not_called()

    def test_changed_package_or_member_is_never_loaded(self):
        (self.directory/'msvcp140.dll').write_bytes(b'damaged')
        with patch.object(vc, 'DIGEST', '0'*64), self.assertRaises(vc.RepairError):
            vc.ensure(True, self.events.append)
        vc.MEMBERS['msvcp140_1.dll'] = (len('msvcp140_1.dll'), '0'*64)
        with self.assertRaises(vc.RepairError):
            vc.ensure(True, self.events.append)
        self.verify.assert_not_called()
        self.load.assert_not_called()
        self.assertFalse((self.directory/'msvcp140_1.dll').exists())

    def test_unrelated_failure_is_not_treated_as_missing_runtime(self):
        self.load.side_effect = RuntimeError('model failed')
        with self.assertRaisesRegex(RuntimeError, 'model failed'):
            vc.ensure(True, self.events.append)
        self.download.assert_not_called()

    def test_recheck_failure_does_not_claim_ready(self):
        self.load.return_value = None
        with self.assertRaisesRegex(vc.RepairError, '仍无法使用'):
            vc.ensure(True, self.events.append)
        self.assertEqual(self.load.call_count, 2)

    def test_linked_library_is_rejected_before_probe_or_write(self):
        try:
            (self.directory/'msvcp140.dll').symlink_to(self.archive)
        except OSError:
            self.skipTest('symlinks not supported')
        with self.assertRaises(ValueError):
            vc.ensure(True, self.events.append)
        self.load.assert_not_called()
        self.download.assert_not_called()

    def test_permission_error_explains_how_to_retry(self):
        self.load.return_value = None
        self.verify.side_effect = PermissionError()
        with self.assertRaisesRegex(vc.RepairError, '退出 Stella'):
            vc.ensure(True, self.events.append)
        self.assertEqual(list(self.directory.iterdir()), [])
