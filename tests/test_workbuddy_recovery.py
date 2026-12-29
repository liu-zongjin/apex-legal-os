"""Exercise the actual browser/MCP handoff across disposable server lifetimes."""
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import workbuddy_connector, workbuddy_recovery
from tests import test_workbuddy_tasks as handoff


class _Servers:
    prepare = handoff.HandoffTests.prepare
    post = handoff.HandoffTests.post
    read = handoff.HandoffTests.read
    submit = handoff.HandoffTests.submit
    approve = handoff.HandoffTests.approve
    bind_folder = handoff.HandoffTests.bind_folder
    material = handoff.HandoffTests.material

    def setUp(self):
        handoff.HandoffTests.setUp(self)
        self.client.close()
        self.folder = self.app.pairing.parent / "temporary"
        self.server = ExitStack()
        self.addCleanup(self.server.close)
        self.restart()

    def restart(self):
        self.server.close()
        api = FastAPI()
        api.include_router(workbuddy_connector.create_router(
            self.app.runtime, self.app.get_db, self.app.list_articles, str,
            workbuddy_config=self.app.config, action=self.app.action))
        self.app.client = self.client = self.server.enter_context(
            TestClient(api, base_url=self.app.origin, client=("127.0.0.1", 49200)))


class RecoveryTests(_Servers, unittest.TestCase):
    def test_unavailable_storage_keeps_running_without_writing_cleartext(self):
        with patch.object(workbuddy_recovery, "_protect", side_effect=OSError):
            key = self.prepare("research", text="匿名任务")
            self.assertTrue(self.post("details", id=key)["recovery_error"])
            self.read(key)
            self.submit(key, result="答复")
            self.assertFalse(list(self.folder.glob("*")))


@unittest.skipUnless(workbuddy_recovery.PLATFORM in ("darwin", "win32"), "macOS / Windows system encryption")
class NativeRecoveryTests(_Servers, unittest.TestCase):
    def setUp(self):
        # Keep copies in an isolated root even when cleanup is intentionally refused.
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        directory = patch.object(tempfile, "tempdir", str(Path(root.name).resolve()))
        directory.start()
        self.addCleanup(directory.stop)
        super().setUp()

    def test_recent_window_after_restarts_and_expiry(self):
        headers = {**self.headers, "X-Stella-Recent":"1"}
        keys = []
        for i in range(10):
            key = self.prepare("custom", text=f"匿名要求 {i}")
            self.read(key)
            self.submit(key, result=f"临时正文 {i}")
            keys.append(workbuddy_connector._digest(key))
        self.restart()
        live = self.client.get(handoff.BASE, headers=headers).json()
        self.assertEqual(len(live["items"]),10)
        self.assertFalse(live["past"])
        with patch("backend.workbuddy_tasks.time.monotonic",return_value=10**12):
            self.client.get(handoff.BASE, headers=headers)
        self.restart()
        recent = self.client.get(handoff.BASE, headers=headers).json()
        self.assertFalse(recent["items"])
        # The ninth entry enables the history link, only eight rows are displayed.
        self.assertEqual([t["id"] for t in recent["past"]],keys[::-1][:9])
        self.assertNotIn("匿名要求",str(recent))
        self.assertNotIn("临时正文",str(recent))
        self.assertEqual(len(self.client.get("/api/workbuddy/activity?kind=read").json()["items"]),10)

    def test_cancelled_followup_cannot_restore_an_older_turn_over_the_saved_chat(self):
        self.headers.update({"X-Stella-History":"1", "X-Stella-Retention":"always"})
        original = self.prepare("research", text="核对提交日期")
        self.read(original)
        self.submit(original, result="首次答复")
        second = self.post("continue", source_id=original, text="补充材料")["id"]
        self.read(second)
        self.submit(second, result="第二次答复")
        third = self.post("continue", source_id=second, text="最后追问")["id"]
        self.post("cancel", id=third)
        self.restart()
        self.assertFalse(self.client.get(handoff.BASE, headers=self.headers).json()["items"])
        row, = self.post("history", omit_active=True, query="首次答复 第二次答复 最后追问")["items"]
        recent = self.client.get(handoff.BASE, headers={**self.headers, "X-Stella-Recent":"1"}).json()
        self.assertFalse(recent["items"])
        self.assertEqual([item["id"] for item in recent["past"] if item.get("archived")], [row["id"]])
        self.post("continue", 409, source_id=second, text="旧窗口")
        saved = self.post("saved", id=row["id"])
        reply = self.post("continue", id=row["id"], revision=saved["revision"], text="接着讨论")
        self.assertIn("最后追问", self.read(reply["id"])["user_request"])

    def test_relaunch_keeps_id_pickup_and_result(self):
        self.headers["X-Stella-Retention"] = ""
        key = self.prepare("research", text="匿名查询甲")
        with patch.object(workbuddy_connector, "_open_workbuddy"), \
                patch.object(workbuddy_connector, "return_target", return_value={"bundle":"example"}):
            self.post("open", id=key)
        self.restart()
        first = self.post("details", id=key)
        self.assertEqual(first["state"], "waiting")
        self.assertTrue(first["launched_at"])
        with patch.object(workbuddy_connector, "return_to_stella") as wake:
            self.assertEqual(self.read(key)["user_request"], "匿名查询甲")
            self.restart()
            self.read(key)
            wake.assert_called_once_with({"bundle":"example"})
        self.assertEqual(self.post("details", id=key)["state"], "reading")
        self.submit(key, result="本机答复乙")
        self.assertFalse(list(self.folder.glob("*.inputs")))
        self.restart()
        detail = self.post("details", id=key)
        self.assertEqual(detail["result"], "本机答复乙")
        self.assertLessEqual(detail["remaining"], first["remaining"])
        self.assertFalse(self.post("history")["items"])
        raw = next(self.folder.glob("*.task")).read_bytes()
        for value in ["匿名查询甲", "本机答复乙", json.loads(self.app.pairing.read_bytes())["token"], key]:
            self.assertNotIn(value.encode(), raw)

    def test_whole_files_and_review_still_require_confirmation(self):
        self.headers["X-Stella-Materials"] = "originals-v1"
        key = self.prepare(files=[("附件.txt", b"sample")])
        self.restart()
        copy = Path(self.read(key)["workspace_files"][0]["workspace_file"])
        self.restart()
        self.assertEqual(copy.read_bytes(), b"sample")
        self.submit(key, case_draft=handoff.DRAFT)
        self.assertFalse(copy.exists())
        self.restart()
        self.assertEqual(self.post("details", id=key)["draft"], handoff.DRAFT)
        self.app.action.assert_not_called()
        self.post("confirm", id=key, clients=[0], unassigned=False)
        self.restart()
        self.post("confirm", id=key, clients=[0], unassigned=False)
        self.app.action.assert_called_once()

    def test_scope_requires_same_original_after_restore(self):
        self.headers["X-Stella-Materials"] = "originals-v1"
        self.app.enable(case_materials=True)
        self.bind_folder()
        original = self.app.runtime / "附件.txt"
        original.write_bytes(b"example")
        scope = self.approve(dict(self.post("case-scope", case_id=1), paths=[original.name]))
        key = self.prepare("custom", case_id="1", text="核对", case_scope=json.dumps(scope))
        self.restart()
        self.read(key)
        self.restart()
        copy = Path(self.material(key, "workspace", file_id=1)["workspace_file"])
        self.assertEqual(copy.read_bytes(), original.read_bytes())
        original.write_bytes(b"changed version")
        self.restart()
        self.material(key, "workspace", status=409, file_id=1)
        self.post("cancel", id=key)
        self.assertFalse(copy.exists())
        self.restart()
        self.read(key, status=404)

    def test_paged_materials_continue_and_original_archive_retries_once(self):
        key = self.prepare("custom", text="测试", files=[("附件.txt", b"a"*6200)])
        self.assertEqual(self.read(key)["next_page"], 2)
        self.restart()
        self.assertEqual(self.read(key, 2)["text"], "a"*200)
        self.submit(key, result="完成")
        key = self.prepare("archive", case_id=1, files=[("甲.txt", b"a"), ("乙.txt", b"b")])
        self.read(key)
        for i, name in enumerate(("甲.txt", "乙.txt"), 1):
            self.restart()
            args = dict(request_id=f"{key}.{i}", filename=name, case_id=1)
            self.assertEqual(self.call("stella_add_material", args).status_code, 200)
            self.restart()
            self.assertTrue(self.call("stella_add_material", args).json()["replayed"])
        self.assertEqual(self.app.action.call_count, 2)

    def test_expiry_revoke_and_replacing_connection_fail_closed(self):
        key = self.prepare("research", text="过期任务")
        self.server.close()
        with patch("time.time", return_value=time.time()+1801):
            self.restart()
            self.read(key, status=404)
        key = self.prepare("research", text="变更授权")
        self.app.enable(knowledge=False, schedule=True)
        self.app.enable(knowledge=True)
        self.restart()
        self.read(key, status=404)
        key = self.prepare("research", text="断开授权")
        self.client.delete("/api/workbuddy/settings", headers=self.headers)
        self.app.enable(knowledge=True)
        self.restart()
        self.read(key, status=404)
        self.headers["X-Stella-Materials"] = "originals-v1"
        key = self.prepare("research", files=[("附件.txt", b"sample")])
        copy = Path(self.read(key)["workspace_files"][0]["workspace_file"])
        self.server.close()
        self.assertTrue(copy.is_file())
        grant = json.loads(self.app.pairing.read_bytes())
        self.app.pairing.write_text(json.dumps(dict(grant, token="other-grant")))
        self.restart()
        self.read(key, status=404)
        self.assertFalse(copy.parent.exists())
        self.assertFalse(list(self.folder.glob("*")))

    def test_corrupt_cache_isolated_from_other_tasks(self):
        self.headers["X-Stella-Materials"] = "originals-v1"
        key = self.prepare(files=[("附件.txt", b"sample")])
        copy = Path(self.read(key)["workspace_files"][0]["workspace_file"])
        path = next(self.folder.glob("*.task"))
        other = self.prepare("research", text="可用记录")
        self.server.close()
        data = bytearray(path.read_bytes())
        data[-1] ^= 1
        path.write_bytes(data)
        self.restart()
        self.read(key, status=404)
        self.assertFalse(copy.parent.exists())
        self.assertEqual(self.read(other)["user_request"], "可用记录")

    def test_cleanup_cannot_target_another_task_or_replaced_directory(self):
        self.headers["X-Stella-Materials"] = "originals-v1"
        keys = [self.prepare(files=[("附件.txt", b"sample")]) for _ in range(3)]
        paths = [self.folder / (workbuddy_connector._digest(k) + ".task") for k in keys]
        copies = [Path(self.read(k)["workspace_files"][0]["workspace_file"]) for k in keys]
        self.server.close()
        paths[0].write_bytes(b"damaged")
        paths[0].with_suffix(".folders").write_bytes(paths[1].with_suffix(".folders").read_bytes())
        paths[2].unlink()
        copies[2].parent.rename(copies[2].parent.with_name("original"))
        copies[2].parent.mkdir()
        copies[2].write_bytes(b"unrelated")
        self.restart()
        self.read(keys[0], status=404)
        self.read(keys[2], status=404)
        self.assertEqual(self.read(keys[1])["workspace_files"][0]["workspace_file"], str(copies[1]))
        self.assertEqual(copies[1].read_bytes(), b"sample")
        self.assertEqual(copies[2].read_bytes(), b"unrelated")
        self.post("cancel", id=keys[1])

    def test_interrupted_publication_cannot_be_replayed(self):
        from threading import Lock
        from backend.workbuddy_tasks import Tasks

        grant = json.loads(self.app.pairing.read_bytes())
        store = workbuddy_recovery.Recovery(self.app.pairing.parent, workbuddy_connector._atomic_write)
        tasks = Tasks(Lock(), recovery=store)
        task = tasks.add(grant["token"], "pdf_split", "", None, [{}], {}, ["示例.pdf"])
        tasks.read(task, 1)
        tasks.checkpoint(task["id"], writing=True)
        tasks.shutdown()
        self.restart()
        self.submit(task["id"], result="已提交", status=404)
        self.assertFalse(list(self.folder.glob("*")))

    def test_pleading_sample_amounts_still_checked_after_restart(self):
        from tests.test_pleadings import sample

        self.headers["X-Stella-Materials"] = "originals-v1"
        options = dict(pleadings=dict(items=[dict(kind="defence", sample=0, reference="writing")]))
        response = self.client.post(handoff.BASE, headers=self.headers,
            data=dict(kind="custom", text="起草答辩", options=json.dumps(options)),
            files=[("sample", ("范本.docx", sample("转让价款为250,800.08元。")))])
        self.assertEqual(response.status_code, 200)
        key = response.json()["id"]
        self.restart()
        self.read(key)
        result = dict(documents=[dict(kind="defence", text="经核对，货款尚欠250800.08元。")])
        self.submit(key, result=json.dumps(result))
        checks = self.post("details", id=key)["draft_result"]["checks"]
        self.assertIn("金额", str(checks["旧案信息"]))

    def test_temporary_document_available_until_saved(self):
        self.headers["X-Stella-Materials"] = "originals-v1"
        self.bind_folder()
        options = dict(pleadings=dict(items=[dict(kind="response")], autosave=False))
        key = self.prepare("custom", case_id=1, text="起草", options=json.dumps(options))
        self.restart()
        self.read(key)
        result = dict(documents=[dict(kind="response", text="答辩意见")])
        self.submit(key, result=json.dumps(result))
        self.restart()
        draft = self.post("details", id=key)["draft_result"]
        self.assertFalse(draft["saved"])
        args = dict(case_id=1, id=key, version_id=draft["id"])
        self.assertTrue(self.post("pleading-save", **args)["saved"])
        self.restart()
        self.assertTrue(self.post("details", id=key)["draft_result"]["saved"])
        self.assertEqual(len(self.post("pleading-history", case_id=1)["items"]), 1)
