"""Local editor previews. External programs are always mocked, using anonymous documents."""
from io import BytesIO
import os
from pathlib import Path
from stat import S_IMODE
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from docx import Document
from fastapi import HTTPException
import fitz
from lxml import etree as ET

from backend import document_preview_local as local


class LocalPreviewTests(unittest.TestCase):
    def setUp(self):
        stream = BytesIO()
        draft = Document()
        draft.add_paragraph("匿名文书")
        draft.add_page_break()
        draft.add_paragraph("另一页")
        draft.save(stream)
        self.blob = stream.getvalue()
        with fitz.open() as doc:
            doc.new_page()
            doc.new_page()
            self.pdf = doc.tobytes()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.wps = self.root / "wps.app"
        self.word = self.root / "Microsoft Word.app"
        self.word.mkdir()
        self.cli = self.wps / "Contents/MacOS/wpscli"
        self.cli.parent.mkdir(parents=True)
        self.cli.touch()
        self.set_patch(local, "sys", SimpleNamespace(platform="darwin"))
        self.set_patch(Path, "home", return_value=self.root)
        self.set_patch(local, "_WPS_APP", self.wps)
        self.set_patch(local, "_WORD_APP", self.word)
        self.set_patch(local, "_WPS_TMP", self.root)
        self.office = self.set_patch(local.renderer, "_office", return_value=None)
        self.run = self.set_patch(subprocess, "run")
        self.startfile = self.set_patch(os, "startfile", create=True)

    def set_patch(self, *args, **kwargs):
        ctx = patch.object(*args, **kwargs)
        self.addCleanup(ctx.stop)
        return ctx.start()

    def test_wps_converts_in_unique_private_dirs_and_removes_them(self):
        roots = []

        def render(args, **kwargs):
            root = kwargs["cwd"]
            self.assertEqual(root.parent, self.root)
            self.assertNotIn(root, roots)
            roots.append(root)
            self.assertEqual(args[:4], [str(self.cli), "word2pdf", str(root / "draft.docx"), "--output"])
            self.assertEqual(Path(args[4]), root)
            self.assertFalse(kwargs.get("shell"))
            self.assertLessEqual(kwargs["timeout"], 15)
            self.assertEqual((root / "draft.docx").read_bytes(), self.blob)
            (root / "draft.pdf").write_bytes(self.pdf)

        self.run.side_effect = render
        self.assertEqual(local.render_pdf(self.blob), (self.pdf, "WPS"))
        self.assertEqual(local.preview_pdf(self.blob), self.pdf)
        self.assertEqual(len(roots), 2)
        self.assertFalse(any(r.exists() for r in roots))
        self.office.assert_not_called()

    def test_failed_wps_uses_clean_office_profile_and_reports_converter(self):
        roots = []
        self.office.return_value = self.root / "soffice"

        def render(args, **kwargs):
            root = kwargs["cwd"]
            roots.append(root)
            if args[0] == str(self.cli):
                (root / "draft.pdf").write_bytes(b"%PDF-broken")
                return
            self.assertNotEqual(roots[0], root)
            self.assertFalse(roots[0].exists())
            self.assertEqual(args[:3], [str(self.office.return_value), "-env:UserInstallation=" +
                                       (root / "profile").as_uri(), "--headless"])
            self.assertTrue((root / "profile/user/registrymodifications.xcu").is_file())
            (root / "draft.pdf").write_bytes(self.pdf)

        self.run.side_effect = render
        self.assertEqual(local.render_pdf(self.blob), (self.pdf, "LibreOffice"))
        self.assertFalse(any(r.exists() for r in roots))

    def test_rejects_damaged_docs_and_external_relationships_before_opening(self):
        buffer = BytesIO()
        with ZipFile(BytesIO(self.blob)) as archive, ZipFile(buffer, "w") as new:
            for name in archive.namelist():
                raw = archive.read(name)
                if name == "word/_rels/document.xml.rels":
                    raw = raw.replace(b'Target="styles.xml"', b'TargetMode="External" Target="styles.xml"')
                new.writestr(name, raw)
        for blob in (b"not a document", buffer.getvalue()):
            for action in (local.render_pdf, local.open_wps_copy, local.open_word_copy):
                with self.assertRaises(ValueError):
                    action(blob)
        self.run.assert_not_called()

    def emf_parts(self):
        with ZipFile(BytesIO(self.blob)) as archive:
            parts = {name: archive.read(name) for name in archive.namelist()}
        del parts["docProps/thumbnail.jpeg"]
        parts["docProps/thumbnail.emf"] = b"opaque thumbnail - do not render"
        parts["_rels/.rels"] = parts["_rels/.rels"].replace(b"thumbnail.jpeg", b"thumbnail.emf")
        parts["[Content_Types].xml"] = parts["[Content_Types].xml"].replace(
            b'Extension="jpeg" ContentType="image/jpeg"', b'Extension="emf" ContentType="image/x-emf"')
        return parts

    @staticmethod
    def package(parts, compression=ZIP_DEFLATED):
        stream = BytesIO()
        with ZipFile(stream, "w", compression) as archive:
            for name, data in parts.items():
                archive.writestr(name, data)
        return stream.getvalue()

    def test_only_local_copies_omit_wps_emf_thumbnail(self):
        parts = self.emf_parts()
        original = self.package(parts)
        with self.assertRaises(HTTPException):
            local.renderer._inspect(original)

        def check_copy(blob):
            local.renderer._inspect(blob)
            with ZipFile(BytesIO(blob)) as archive:
                self.assertEqual(set(archive.namelist()), set(parts) - {"docProps/thumbnail.emf"})
                for name in archive.namelist():
                    if name in ("_rels/.rels", "[Content_Types].xml"):
                        before = ET.fromstring(parts[name])
                        after = ET.fromstring(archive.read(name))
                        keep = [e.attrib for e in before if e.get("Extension") != "emf"
                                and e.get("Target") != "docProps/thumbnail.emf"]
                        self.assertEqual([e.attrib for e in after], keep)
                    else:
                        self.assertEqual(archive.read(name), parts[name])

        def render(args, **kwargs):
            root = kwargs["cwd"]
            check_copy((root / "draft.docx").read_bytes())
            if args[0] != str(self.cli):
                (root / "draft.pdf").write_bytes(self.pdf)

        self.office.return_value = self.root / "soffice"
        self.run.side_effect = render
        self.assertEqual(local.render_pdf(original), (self.pdf, "LibreOffice"))
        self.assertEqual(self.run.call_count, 2)
        self.run.side_effect = None
        with patch.object(local, "Timer") as timer:
            local.open_wps_copy(original)
            expiry = timer.call_args
            self.addCleanup(expiry.args[1], *expiry.kwargs["args"])
            check_copy(Path(self.run.call_args.args[0][-1]).read_bytes())
        with ZipFile(BytesIO(original)) as archive:
            self.assertEqual(parts, {name: archive.read(name) for name in archive.namelist()})

    def test_unsafe_or_ambiguous_emf_is_never_rendered(self):
        parts = self.emf_parts()
        rels, types, body = "_rels/.rels", "[Content_Types].xml", "word/_rels/document.xml.rels"
        thumb = b"docProps/thumbnail.emf"
        thumbnail_rel = ET.tostring(next(e for e in ET.fromstring(parts[rels]) if e.get("Target") == thumb.decode()))
        cases = {
            "missing relation": {rels: parts[rels].replace(b"/metadata/thumbnail", b"/image")},
            "wrong target": {rels: parts[rels].replace(thumb, b"docProps/core.xml")},
            "external": {rels: parts[rels].replace(b'Target="' + thumb, b'TargetMode="External" Target="' + thumb)},
            "duplicate id": {rels: parts[rels].replace(b'rId2', b'rId1')},
            "duplicate relation": {rels: parts[rels].replace(b"</Relationships>", thumbnail_rel.replace(
                b'rId2', b'rId5') + b"</Relationships>")},
            "spoofed namespace": {rels: parts[rels].replace(b"<Relationship Id=", b'<Relationship xmlns="urn:fake" Id=')},
            "invalid XML": {rels: parts[rels][:-20]},
            "doctype": {rels: parts[rels].replace(b"<Relationships ", b"<!DOCTYPE Relationships><Relationships ")},
            "unexpected type": {types: parts[types].replace(b'image/x-emf', b'application/octet-stream')},
            "duplicate declaration": {types: parts[types].replace(
                b"</Types>", b'<Default Extension="emf" ContentType="image/x-emf"/></Types>')},
            "body image": {body: parts[body].replace(b'styles.xml', b'../' + thumb)},
            "other metafile": {"word/media/body.emf": b"opaque"},
            "nonempty directory": {"docProps/thumbnail.emf/": b"opaque"},
            "ambiguous archive": {"docProps/thumbnail.EMF": b"opaque"},
            "external after removal": {body: parts[body].replace(
                b'Target="styles.xml"', b'TargetMode="External" Target="styles.xml"')},
        }
        packages = {reason: self.package({**parts, **changes}) for reason, changes in cases.items()}
        duplicate = BytesIO(self.package(parts))
        with ZipFile(duplicate, "a") as archive, self.assertWarns(UserWarning):
            archive.writestr(thumb.decode(), b"another thumbnail")
        packages["repeated entry"] = duplicate.getvalue()
        packages["thumbnail CRC"] = self.package(parts, ZIP_STORED).replace(b"opaque thumbnail", b"broken thumbnail")
        for reason, blob in packages.items():
            for action in (local.render_pdf, local.open_wps_copy, local.open_word_copy):
                with self.subTest(reason=reason, action=action.__name__), self.assertRaises(ValueError):
                    action(blob)
        self.run.assert_not_called()

    def test_render_busy_timeout_and_linked_output(self):
        with local._RENDER, self.assertRaisesRegex(ValueError, "另一份文书"):
            local.render_pdf(self.blob)
        self.run.assert_not_called()
        self.run.side_effect = subprocess.TimeoutExpired("private-path", 15)
        with self.assertRaises(ValueError) as exc:
            local.render_pdf(self.blob)
        self.assertNotIn("private-path", str(exc.exception))
        self.assertFalse(self.run.call_args.kwargs["cwd"].exists())

        def replace(args, **kwargs):
            target = kwargs["cwd"] / "draft.pdf"
            target.write_bytes(self.pdf)
            os.link(target, kwargs["cwd"] / "other.pdf")

        self.run.side_effect = replace
        with self.assertRaises(ValueError):
            local.render_pdf(self.blob)
        self.assertFalse(self.run.call_args.kwargs["cwd"].exists())

    def test_no_wps_or_office_gives_export_fallback(self):
        local.sys.platform = "win32"
        with patch.dict(os.environ, clear=True):
            self.assertEqual(local.office_apps(), [])
            for action in (local.render_pdf, local.open_wps_copy, local.open_word_copy):
                with self.assertRaisesRegex(ValueError, "导出"):
                    action(self.blob)
        self.run.assert_not_called()
        self.startfile.assert_not_called()

    def test_word_copy_uses_only_selected_mac_app_and_rechecks_at_launch(self):
        self.assertEqual(local.office_apps(), ["word", "wps"])
        with patch.object(local, "Timer") as timer:
            local.open_word_copy(self.blob)
            expiry = timer.call_args
            args = self.run.call_args.args[0]
            self.assertEqual(args[:3], ["/usr/bin/open", "-a", str(self.word)])
            path = Path(args[3])
            self.assertEqual(path.read_bytes(), self.blob)
            self.assertFalse(path.stat().st_mode & 0o200)
            self.assertEqual(expiry.args[0], 1800)
            expiry.args[1](*expiry.kwargs["args"])
            self.assertFalse(path.parent.exists())
        self.word.rmdir()
        with self.assertRaisesRegex(ValueError, "Microsoft Word"):
            local.open_word_copy(self.blob)
        self.assertEqual(local.office_apps(), ["wps"])
        self.run.assert_called_once()
        self.startfile.assert_not_called()

    def test_windows_launch_uses_fixed_executable_and_read_only_snapshot(self):
        local.sys.platform = "win32"
        programs = self.root / "Program Files"
        user = self.root / "Local"
        word = programs / "Microsoft Office/root/Office16/WINWORD.EXE"
        wps = user / "Kingsoft/WPS Office/12.10/office6/wps.exe"
        for path in (word, wps, user / "Kingsoft/WPS Office/12.9/office6/wps.exe"):
            path.parent.mkdir(parents=True)
            path.touch()
        env = {"ProgramFiles": str(programs), "LOCALAPPDATA": str(user)}
        with patch.dict(os.environ, env, clear=True), patch.object(local, "Timer") as timer:
            self.assertEqual(local.office_apps(), ["word", "wps"])
            for action, binary in ((local.open_word_copy, word), (local.open_wps_copy, wps)):
                action(self.blob)
                expiry = timer.call_args
                folder = expiry.kwargs["args"][0]
                path, = Path(folder.name).resolve().glob("*.docx")
                self.assertEqual(self.startfile.call_args.args, (str(binary),))
                self.assertEqual(self.startfile.call_args.kwargs, {"arguments": subprocess.list2cmdline([str(path)])})
                self.assertEqual(path.read_bytes(), self.blob)
                self.assertFalse(path.stat().st_mode & 0o200)
                expiry.args[1](*expiry.kwargs["args"])
                self.assertFalse(path.parent.exists())
            self.run.assert_not_called()
            self.assertEqual(self.startfile.call_count, 2)

    def test_busy_copy_stays_read_only_until_retry(self):
        local.sys.platform = "win32"
        slots = self.set_patch(local, "_OPEN_COPIES")
        self.set_patch(local, "_office_path", return_value=self.word)
        with patch.object(local, "Timer") as timer:
            local.open_word_copy(self.blob)
            expiry = timer.call_args
            folder, path, _ = expiry.kwargs["args"]
            self.addCleanup(folder.cleanup)

            # Word still owns the open file. It must not be made writable.
            with patch.object(Path, "rename", side_effect=PermissionError("in use")):
                expiry.args[1](*expiry.kwargs["args"])
            self.assertEqual(path.read_bytes(), self.blob)
            self.assertFalse(path.stat().st_mode & 0o200)
            slots.release.assert_not_called()
            retry = timer.call_args
            self.assertEqual(retry.args[0], 60)

            # A transient second lock races the directory cleanup after rename.
            retired = path.with_suffix(".expired")

            def locked_cleanup():
                retired.chmod(0o600)
                raise PermissionError("still busy")

            with patch.object(folder, "cleanup", side_effect=locked_cleanup):
                retry.args[1](*retry.kwargs["args"])
            self.assertFalse(retired.stat().st_mode & 0o200)
            slots.release.assert_not_called()
            last = timer.call_args
            last.args[1](*last.kwargs["args"])
            self.assertFalse(path.parent.exists())
            self.assertEqual(timer.call_count, 3)
            slots.release.assert_called_once_with()

    def test_copy_cleanup_retries_are_bounded(self):
        local.sys.platform = "win32"
        slots = self.set_patch(local, "_OPEN_COPIES")
        self.set_patch(local, "_office_path", return_value=self.wps)
        with patch.object(local, "Timer") as timer:
            local.open_wps_copy(self.blob)
            folder, path, _ = timer.call_args.kwargs["args"]
            self.addCleanup(folder.cleanup)
            with patch.object(Path, "rename", side_effect=PermissionError("private-path")):
                with self.assertLogs(local.__name__, level="WARNING") as log:
                    for i in range(31):
                        slots.release.assert_not_called()
                        attempt = timer.call_args_list[i]
                        attempt.args[1](*attempt.kwargs["args"])
            self.assertEqual(timer.call_count, 31)
            self.assertEqual(len(log.output), 1)
            self.assertNotIn("private-path", log.output[0])
            self.assertFalse(path.stat().st_mode & 0o200)
            slots.release.assert_called_once_with()

    def test_cleanup_cannot_start_another_timer_on_shutdown(self):
        slots = self.set_patch(local, "_OPEN_COPIES")
        with patch.object(local, "Timer") as timer:
            local.open_word_copy(self.blob)
            expiry = timer.call_args
            folder, path, shutdown = expiry.kwargs["args"]
            self.addCleanup(folder.cleanup)
            timer.return_value.start.side_effect = RuntimeError("shutting down")
            with patch.object(folder, "cleanup", side_effect=PermissionError("busy")):
                with self.assertLogs(local.__name__, level="WARNING"):
                    expiry.args[1](*expiry.kwargs["args"])
                self.assertFalse(path.stat().st_mode & 0o200)
                slots.release.assert_called_once_with()
            # The process exit handler may already be in flight.
            shutdown()
            self.assertFalse(path.parent.exists())
            self.assertEqual(timer.call_count, 2)
            slots.release.assert_called_once_with()

    @unittest.skipIf(os.name == "nt", "Windows symlink creation may require elevation")
    def test_linked_office_installations_are_not_offered_or_launched(self):
        self.word.rmdir()
        self.word.symlink_to(self.wps, target_is_directory=True)
        self.assertEqual(local.office_apps(), ["wps"])
        local.sys.platform = "win32"
        binary = self.root / "Microsoft Office/Office16/WINWORD.EXE"
        binary.parent.mkdir(parents=True)
        binary.symlink_to(self.cli)
        with patch.dict(os.environ, {"ProgramFiles": str(self.root)}, clear=True):
            self.assertEqual(local.office_apps(), [])
            with self.assertRaisesRegex(ValueError, "Microsoft Word"):
                local.open_word_copy(self.blob)
        self.startfile.assert_not_called()
        self.run.assert_not_called()

    @unittest.skipIf(os.name == "nt", "Mac read-only WPS copy")
    def test_open_temporary_read_only_copy_and_expire(self):
        with patch.object(local, "Timer") as timer:
            self.assertIsNone(local.open_wps_copy(self.blob))
            self.assertIsNone(local.open_wps_copy(self.blob))
            paths = [Path(call.args[0][3]) for call in self.run.call_args_list]
            self.assertEqual(len({path.name for path in paths}), 2)
            self.assertEqual(timer.return_value.start.call_count, 2)
            for call, path, expired in zip(self.run.call_args_list, paths, timer.call_args_list):
                self.assertEqual(call.args[0][:3], ["/usr/bin/open", "-a", str(self.wps)])
                self.assertEqual(path.read_bytes(), self.blob)
                self.assertEqual(S_IMODE(path.stat().st_mode), 0o400)
                self.assertEqual(S_IMODE(path.parent.stat().st_mode), 0o500)
                self.assertEqual(expired.args[0], 1800)
                expired.args[1](*expired.kwargs["args"])
                self.assertFalse(path.parent.exists())

    def test_open_failure_releases_and_removes_temporary_copy(self):
        self.run.side_effect = OSError("private-path")
        with self.assertRaisesRegex(ValueError, "导出"):
            local.open_wps_copy(self.blob)
        path = Path(self.run.call_args.args[0][-1])
        self.assertFalse(path.parent.exists())
