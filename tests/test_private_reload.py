"""A broken worktree must not displace the service the desktop is using."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import private_reload as reload
from scripts import private_server, private_smoke


@unittest.skipUnless(os.name == "posix", "The private Mac launcher uses POSIX file descriptors")
class PrivateReloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.store = self.root / reload.STORE
        self.store.mkdir(mode=0o700, parents=True)
        for name in (*reload.SERVICE_FILES, "backend/main.py", "frontend/index.html", "fada-wang/page.html"):
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_text("original")
        probe = patch.object(private_smoke, "verify_candidate")
        self.verify = probe.start()
        self.addCleanup(probe.stop)
        self.main = self.root / "backend/main.py"
        self.server = SimpleNamespace(server_state=SimpleNamespace(tasks=set()), should_exit=False)
        self.running = reload.Workspace(reload.prepare(self.root, reload.revision(self.root)))
        self.running.ready()
        self.verify.reset_mock()

    def test_invalid_edit_keeps_running_copy_through_cold_restart(self):
        self.main.write_text("from .missing import route")
        self.verify.side_effect = RuntimeError("import failed")
        with patch.object(reload, "SETTLE_SECONDS", 0), patch.object(
            self.running.stop, "wait", side_effect=[False, False, True]
        ) as pause, patch.object(self.running.stop, "is_set", side_effect=lambda: pause.call_count >= 3):
            with self.assertLogs(reload.LOG, level="ERROR"):
                self.running.watch(self.server)
        self.assertEqual(self.verify.call_count, 1)
        self.assertEqual(self.running.status, "rejected")
        self.assertFalse(self.server.should_exit)
        self.assertEqual((self.running.release / "backend/main.py").read_text(), "original")
        with patch.object(private_server, "_execute") as execute:
            private_server.launch_verified(self.root)
            execute.assert_called_once_with(self.running.release)

    def test_verified_editor_includes_the_font_shaper_and_tracks_updates(self):
        asset = Path("frontend/document-editor/harfbuzz.wasm")
        (self.root / asset).parent.mkdir()
        (self.root / asset).write_bytes(b"\x00asm\x01\x00\x00\x00")
        candidate = reload.prepare(self.root, reload.revision(self.root))
        self.assertEqual((candidate / asset).read_bytes(), (self.root / asset).read_bytes())
        self.assertNotEqual((candidate / "frontend-revision").read_text(),
                            (self.running.release / "frontend-revision").read_text())
        (self.root / asset).write_bytes(b"updated wasm")
        self.assertNotEqual(reload.revision(self.root), candidate.name)

    def test_edit_during_validation_discards_candidate(self):
        self.main.write_text("revision 2")
        self.verify.side_effect = lambda _: self.main.write_text("revision 3 in progress")
        self.assertIsNone(reload.prepare(self.root, reload.revision(self.root)))
        self.assertEqual(list(self.store.glob("r-*")), [self.running.release])

    def test_newer_edit_while_a_request_is_running_cancels_switch(self):
        self.main.write_text("revision 2")
        candidate = reload.prepare(self.root, reload.revision(self.root))
        self.server.server_state.tasks.add("running")
        def change_again(_timeout):
            self.main.write_text("revision 3 in progress")
            return False
        with patch.object(self.running.stop, "wait", side_effect=change_again):
            self.assertFalse(self.running.request_switch(self.server, candidate))
        self.assertFalse(self.server.should_exit)
        self.assertFalse((self.store / "attempt").exists())

    def test_activation_requires_ready_and_does_not_retry_a_crashed_version(self):
        self.main.write_text("revision 2")
        with patch.object(reload, "SETTLE_SECONDS", 0), patch.object(self.running.stop, "wait", side_effect=[False, False]):
            self.running.watch(self.server)
        self.assertTrue(self.server.should_exit)
        candidate = self.running.next_release
        self.assertEqual(reload.Workspace(self.running.release).rejected, candidate.name)
        self.assertEqual((self.store / "active").read_text(), self.running.release.name)
        self.assertEqual((candidate / "frontend-revision").read_text(),
                         (self.running.release / "frontend-revision").read_text())
        reload.Workspace(candidate).ready()
        self.assertEqual((self.store / "active").read_text(), candidate.name)
        self.assertFalse((self.store / "attempt").exists())

    def test_data_links_and_credentials_stay_out_of_served_tree(self):
        profile = self.root / "profile"
        profile.mkdir()
        (profile / "contacts.json").write_text("private fixture")
        (self.root / "frontend/linked").symlink_to(profile, target_is_directory=True)
        (self.root / "backend/local_ai_secrets.py").write_text("private fixture")
        (self.root / "frontend/linked.json").symlink_to(profile / "contacts.json")
        (self.root / "backend/.env.private").write_text("private fixture")
        self.assertEqual(reload.revision(self.root), self.running.release.name)
        (self.root / "frontend/index.html").write_text("updated")
        candidate = reload.prepare(self.root, reload.revision(self.root))
        self.assertFalse(any(p.is_symlink() or p.read_bytes() == b"private fixture"
                             for p in candidate.rglob("*") if p.is_file()))
        self.assertNotEqual((candidate / "frontend-revision").read_text(),
                            (self.running.release / "frontend-revision").read_text())
