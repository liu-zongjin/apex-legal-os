"""No network, account, system Node or real install directory is used."""
from contextlib import nullcontext
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException
import httpx

from backend import kimi_runtime as runtime, kimi_setup as setup


def archive(files):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as package:
        for name, content in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(content)
            package.addfile(member, io.BytesIO(content))
    return buffer.getvalue()


class SetupTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp)
        self.local = self.root / "local"
        self.system = self.root / runtime.NODE
        self.node = self.local / runtime.NODE
        self.enterContext(patch.object(runtime, "local_dir", return_value=self.local))
        self.enterContext(patch.object(runtime, "_roots", return_value=[self.root]))
        self.enterContext(patch.object(runtime, "_nodes", return_value=[self.system, self.node]))
        self.enterContext(patch.object(subprocess, "run", side_effect=self.version))
        self.payload = archive({
            "package/dist/main.mjs": b"fixture",
            "package/package.json": json.dumps({"name": "@moonshot-ai/kimi-code", "version": "2.11.0",
                                                 "engines": {"node": ">=24.15.0"}}).encode(),
        })
        self.enterContext(patch.object(setup, "_CLI_SHA256", hashlib.sha256(self.payload).hexdigest()))
        self.urls = []
        self.enterContext(patch.object(httpx, "stream", side_effect=self.stream))

    def stream(self, method, url, **options):
        self.urls.append(url)
        self.assertEqual(method, "GET")
        self.assertFalse(options["follow_redirects"])
        return nullcontext(httpx.Response(200, content=self.payload, request=httpx.Request(method, url)))

    def version(self, args, **options):
        self.assertEqual(args[1:], ["--version"])
        self.assertNotIn("NODE_OPTIONS", options["env"])
        return subprocess.CompletedProcess(args, 0, stdout=Path(args[0]).read_bytes())

    def binary(self, path, version):
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(version)
        path.chmod(0o700)

    def test_only_missing_cli_downloaded_and_reused(self):
        self.binary(self.system, b"v24.15.0\n")
        self.assertFalse(runtime.command())
        self.assertFalse(self.local.exists())
        self.assertFalse(self.urls)
        setup.install()
        self.assertEqual(runtime.command(), [str(self.system), str(self.local / runtime.ENTRY)])
        self.assertFalse(self.node.exists())
        setup.install()
        self.assertEqual(self.urls, [setup._CLI_URL])
        self.assertEqual(list(self.local.iterdir()), [self.local / "node_modules"])

    def test_prefer_compatible_node_after_upgrade_without_deleting_fallback(self):
        self.binary(self.system, b"v24.14.0")
        self.binary(self.node, b"v24.24.0")
        setup.install()
        self.assertEqual(runtime.command()[0], str(self.node))
        self.binary(self.system, b"v24.21.0\n")
        self.assertEqual(runtime.command()[0], str(self.system))
        self.assertTrue(self.node.exists())
        self.assertEqual(self.urls, [setup._CLI_URL])

    def test_missing_runtime_only_and_no_reinstall_on_recheck(self):
        self.binary(self.system, b"v24.21.0")
        setup.install()
        self.system.unlink()
        self.assertFalse(runtime.command())
        self.assertEqual(self.urls, [setup._CLI_URL])
        self.payload = archive({"node-test/bin/node": b"v24.24.0", "node-test/LICENSE": b"license"})
        artifact = ("node-test.tar.gz", hashlib.sha256(self.payload).hexdigest())
        with patch.object(setup, "_NODE_FILES", {("darwin", "arm64"): artifact}), \
                patch.object(setup.sys, "platform", "darwin"), patch.object(setup.platform, "machine", return_value="arm64"):
            setup.install()
            setup.install()
        self.assertEqual(runtime.command()[0], str(self.node))
        self.assertEqual(len(self.urls), 2)
        self.assertTrue(self.urls[-1].endswith("/node-test.tar.gz"))

    def test_corrupt_or_traversing_package_never_published(self):
        self.binary(self.system, b"v25.0.0")
        self.payload = archive({"package/../../escaped": b"x"})
        for digest in ("invalid", hashlib.sha256(self.payload).hexdigest()):
            with patch.object(setup, "_CLI_SHA256", digest), self.assertRaises(HTTPException):
                setup.install()
            self.assertEqual(list(self.root.iterdir()), [self.system])

    def test_native_launcher_needs_neither_package(self):
        launcher = self.root / ("kimi.exe" if os.name == "nt" else "kimi")
        self.binary(launcher, b"native")
        setup.install()
        self.assertEqual(runtime.command(), [str(launcher.resolve())])
        self.assertFalse(self.urls)
