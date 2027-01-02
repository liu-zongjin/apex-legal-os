"""Anonymous workflow integration. The server, journal and disk are real; providers are simulated."""

import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend import case_automation as ca, folder_organizer as service
from backend import folder_organizer_plan as plan

BASE = "/api/case-manager/cases/1/organizer/"
FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


class FolderOrganizer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "示例卷宗"
        self.root.mkdir()
        with self.db() as c:
            c.execute("CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT,current_stage TEXT)")
            c.executemany(
                "INSERT INTO case_manager_cases VALUES(?,?,?)",
                [(1, "示例工程案", "一审"), (2, "示例合同", "二审")],
            )
        ca.ensure_case_automation_schema(self.db)
        ca.bind_case_folder(self.db, 1, str(self.root), self.root, self.root.stat())
        app = FastAPI()
        self.calls = []
        self.reads = []
        self.model = {"value": "mock", "label": "模拟引擎", "revision": "m1"}
        service.register(
            app,
            self.db,
            models=lambda: dict(items=[self.model], default_model="mock"),
            parse_file=self.parse,
            call_ai=self.call,
            require_action=lambda request: None,
        )
        self.client = self.enterContext(TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5666)))
        self.enterContext(patch("backend.ai_capabilities.resolve_image_input", return_value=False))

    def db(self):
        c = sqlite3.connect(self.home / "local.db")
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        return c

    def add(self, path, text="示例内容"):
        dest = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
        return dest

    def parse(self, path, allow):
        self.reads.append(path.name)
        return {"content": path.read_text(encoding="utf-8")}

    async def call(self, model, messages):
        text = messages[-1]["content"]
        self.calls.append(text)
        items = json.loads(text.split("\n清单：")[-1])
        return (
            json.dumps(
                dict(
                    business="court",
                    subtype="",
                    recommendation="time",
                    reason="识别收件批次",
                    items=[
                        dict(
                            id=row["id"],
                            kind="证据",
                            stage="一审、二审",
                            party="对方",
                            received="2026-12-30",
                            submitted="2026-12-28",
                            special="鉴定程序",
                            estimated=True,
                            reason="同批收件",
                            events=[dict(date="2026-12-30", estimated=False, label="转交鉴定机构")],
                            group="鉴材",
                            event="工程结算",
                        )
                        for row in items
                    ],
                )
            ),
            "",
            model,
        )

    def post(self, method, d=None, expected=200, **fields):
        if d:
            fields.update(draft_id=d["id"], revision=d["revision"])
        response = self.client.post(BASE + method, json=fields)
        self.assertEqual(response.status_code, expected, response.text[:280])
        return response.json()

    def finish(self, d, state="complete"):
        for _ in range(400):
            d = self.client.get(BASE + "draft", params={"draft_id": d["id"]}).json()
            if not d["running"]:
                self.assertEqual(d["state"], state, d.get("error"))
                return d
            time.sleep(0.015)
        self.fail("任务未完成")

    def views(self, target=""):
        return self.client.get(BASE + "views", params={"target": target}).json()

    def analyze(self, d, mode="smart"):
        job = self.post(
            "analyze",
            d,
            approved=True,
            agent="native",
            model="mock",
            model_revision="m1",
            mode=mode,
            instruction="同批放在一起",
        )
        return self.finish(job, "preview")

    def execute(self, d):
        return self.finish(self.post("execute", d, confirmed=True))

    def test_reopen_smart_preview_saves_review_once_and_keeps_raw_revision(self):
        for name in ("开庭传票", "民事判决书", "授权委托书", "回单"):
            self.add("电子送达/" + name + ".txt")
        for name in ("管辖权异议一审裁定", "管辖权异议二审裁定"):
            self.add("管辖权异议及上诉/" + name + ".txt")
        initial = self.post("scan", all=True)
        with self.db() as c:
            data = service.store.load(c, 1, initial["id"])
        data.update(agent="workbuddy", business="court", strategy="time", special=True)
        for f in data["files"]:
            name = Path(f["src"]).name
            f.update(basis="ai", reading="未调阅", keep=False)
            if "授权" in name:
                service.edit_file(f, {"override": "手选/" + name})
            elif "回单" in name:
                f["keep"] = True
            elif "二审" in name:
                f["conflict"] = "文书标明的阶段与建议不一致"
            else:
                folder = "一审/管辖权异议" if "异议" in name else "一审/20260110电子送达"
                f["route"] = folder + "/" + name
        service.render(data)
        service.store.update(self.db, data)
        before = {p: p.stat().st_mtime_ns for p in self.root.rglob("*")}
        raw = self.finish(data, "preview")
        self.assertTrue(raw["needs_route_review"])
        self.assertEqual(raw["revision"], data["revision"])
        self.post("execute", raw, confirmed=True, expected=409)
        self.post("revise", raw, review_routes=True, scope=[], expected=409)
        reviewed = self.post("revise", raw, review_routes=True)
        self.assertFalse(reviewed["needs_route_review"])
        self.assertEqual(reviewed["revision"], raw["revision"] + 1)
        self.assertEqual(self.finish(reviewed, "preview"), reviewed)
        self.assertEqual(sum(bool(f.get("route_adjusted")) for f in reviewed["files"]), 4)
        for f in reviewed["files"]:
            if "异议" in f["src"]:
                self.assertEqual(Path(f["dst"]).parent.name.lstrip("#"), "管辖权异议")
                self.assertEqual(f["action"], "move")
            elif "授权" in f["src"]:
                self.assertEqual(f["dst"], "手选/授权委托书.txt")
            else:
                self.assertEqual(f["action"], "keep" if "回单" in f["src"] else "stay")
        self.post("revise", raw, review_routes=True, expected=409)
        self.post("revise", reviewed, review_routes=True, expected=409)
        restored = self.post("revise", reviewed, restore=True)
        self.assertEqual(restored["files"], raw["files"])
        self.assertFalse(self.finish(restored, "preview")["needs_route_review"])
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.root.rglob("*")}, before)
        self.assertFalse(self.reads or self.calls)

    def test_preview_authorization_ai_refine_revision_views_incremental_and_undo(self):
        manual = self.add("#鉴定程序/20260101/异议.txt")
        src = self.add("工程结算书.txt", "虚构结算正文")
        scan = self.add("忽略.txt", "绝不传出")
        self.add(".隐藏/忽略.txt")
        sibling = self.home / "绝密范例" / "20261231 其他项目内容"
        sibling.mkdir(parents=True)
        (sibling / "其他项目文件.txt").write_text("绝不读取")
        with patch.object(service, "select_folder", return_value=sibling.parent):
            style = self.post("pick", kind="reference")
        d = self.post("scan", rules=style["rules"])
        self.assertFalse(d["all"])
        self.assertFalse(d["copy"])
        self.assertEqual(len(d["files"]), 3)
        self.assertTrue(d["files"][0]["keep"])
        ignored = next(x for x in d["files"] if x["src"] == scan.name)
        d = self.post("revise", d, ids=[ignored["id"]], fields={"keep": True})
        self.post("execute", d, expected=409)
        self.post(
            "analyze",
            d,
            expected=409,
            approved=True,
            model="mock",
            agent="native",
            mode="full",
            model_revision="m2",
        )
        d = self.analyze(d, "full")
        self.assertFalse(d["error"])
        self.assertEqual(self.reads, [src.name])
        self.assertIn("虚构结算正文", self.calls[0])
        self.assertNotIn("忽略", self.calls[0])
        self.assertNotIn("其他项目", self.calls[0])
        self.assertNotIn("绝密范例", self.calls[0])
        original = d
        d = self.analyze(d, "refine")
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.reads, [src.name])
        self.assertNotIn("虚构结算正文", self.calls[1])
        self.post("execute", original, expected=409, confirmed=True)
        f = next(x for x in d["files"] if x["src"] == src.name)
        self.assertIn("鉴定程序/20261230 鉴材", f["dst"])
        d = self.post("revise", d, ids=[f["id"]], fields={"received": "2026-12-31"})
        self.assertIn("20261231", next(x for x in d["files"] if x["id"] == f["id"])["dst"])
        d = self.post("revise", d, restore=True)
        self.assertEqual(self.views()["targets"], [])
        self.assertTrue(src.is_file())
        preview = d
        d = self.execute(d)
        self.post("execute", preview, expected=409, confirmed=True)
        row = self.views()["items"][0]
        self.assertEqual(row["stages"], ["一审", "二审"])
        self.assertEqual(row["parties"], ["对方"])
        self.assertEqual(len(row["events"]), 3)
        self.assertEqual(row["specials"], ["鉴定程序"])
        self.assertTrue(manual.exists() and scan.exists() and not src.exists())
        self.assertEqual((self.root / row["path"]).read_text(), "虚构结算正文")
        self.assertTrue(next(x for x in self.post("scan")["files"] if x["id"] == row["id"])["keep"])
        self.finish(self.post("history", d, action="undo", confirmed=True), "undone")
        self.assertTrue(src.exists())
        self.assertEqual(self.views()["items"], [])

    def test_policies_distinguish_receipt_submission_and_program(self):
        self.add("证据.txt")
        d = self.post("scan")
        d = self.post(
            "revise",
            d,
            ids=[d["files"][0]["id"]],
            fields=dict(party="对方", submitted="2026-12-28", received="2026-12-30"),
        )
        self.assertEqual(d["files"][0]["dst"], "一审/20261230/证据.txt")
        for options, path in [
            ({"strategy": "party"}, "一审/对方当事人材料/20261228"),
            ({"strategy": "kind"}, "证据/一审证据"),
            ({"evidence": "party"}, "证据/对方当事人材料"),
            ({"business": "arbitration", "strategy": "time"}, "仲裁/20261230"),
        ]:
            d = self.post("revise", d, options=options)
            self.assertEqual(d["files"][0]["dst"], path + "/证据.txt")
        self.post("revise", d, expected=400, ids=[d["files"][0]["id"]], fields={"override": "../逃逸.txt"})
        self.post("revise", d, expected=400, ids=[d["files"][0]["id"]], fields={"received": "2026-02-31"})

    def test_dates_survive_a_move_out_of_a_named_filing_folder(self):
        paths = ["20261120收件/证据.pdf", "20261129申请人提交/答辩状.pdf", "20261118证据册/借款合同.pdf"]
        originals = [self.add(path) for path in paths]
        preview = self.post("revise", self.post("scan", all=True), options={"strategy":"kind"})
        done = self.execute(preview)
        self.assertFalse(done["layout_check"]["changed"])
        rows = {item["name"]:item for item in self.views()["items"]}
        self.assertNotIn("收件", rows["证据.pdf"]["path"])
        self.assertNotIn("提交", rows["答辩状.pdf"]["path"])
        def dates(name):
            return [(e["date"], e["label"].split(" · ")[0]) for e in rows[name]["events"]]
        self.assertEqual(dates("证据.pdf"), [("2026-11-20", "收件")])
        self.assertEqual(dates("答辩状.pdf"), [("2026-11-29", "提交")])
        self.assertFalse(dates("借款合同.pdf"))
        self.finish(self.post("history", done, action="undo", confirmed=True), "undone")
        self.assertTrue(all(path.read_text() == "示例内容" for path in originals))
        self.assertFalse(self.calls or self.reads)

    def test_dense_batches_split_independently_and_undo(self):
        for side in ("我方", "对方"):
            for topic in ("付款凭证", "合同"):
                for i in range(4):
                    self.add(f"{side}当事人材料/证据/20261230{topic}{i}.txt")
        self.add("20261230起诉状.txt")
        self.add("20261230答辩状.txt")
        self.add("20261231合同.txt")
        for i in range(10):
            self.add(f"20261229发票{i}.txt")
        d = self.post("scan", rules={"time": 10})
        paths = {f["src"]: f["dst"] for f in d["files"]}
        self.assertEqual(paths["20261230起诉状.txt"], "一审/20261230/法律文书/20261230起诉状.txt")
        self.assertEqual(paths["20261231合同.txt"], "一审/20261231/20261231合同.txt")
        self.assertEqual(paths["20261229发票0.txt"], "一审/20261229/20261229发票0.txt")
        self.assertEqual(
            paths["我方当事人材料/证据/20261230付款凭证2.txt"],
            "一审/20261230/证据/我方/付款凭证/20261230付款凭证2.txt",
        )
        d = self.execute(d)
        self.assertTrue(all((self.root / p).is_file() for p in paths.values()))
        self.assertEqual(d["cleaned"], 4)
        for side in ("我方", "对方"):
            self.assertFalse((self.root / (side + "当事人材料")).exists())
        again = self.post("scan", all=True, rules={"time": 10})
        self.assertTrue(all(f["action"] == "stay" for f in again["files"]))
        self.finish(self.post("history", d, action="undo", confirmed=True), "undone")
        self.assertTrue(all((self.root / p).is_file() for p in paths))

    def test_distinct_deep_source_topics_survive_rule_changes_without_nesting(self):
        suffix = "一期/甲标段/土建/变更/附件/现场照片/东区/20261231 补充/照片.txt"
        originals = [
            f"#鉴定程序（{topic}）/20261230 {batch}/{suffix}"
            for topic in ("造价", "质量")
            for batch in ("首次送鉴", "补充材料")
        ]
        for name in originals:
            self.add(name)
        d = self.post("scan", all=True)
        self.assertEqual({f["dst"] for f in d["files"]}, set(originals))
        d = self.post("revise", d, options={"date_style": "date"})
        actual = {p.replace("20261230 ", "20261230/") for p in originals}
        self.assertEqual({f["dst"] for f in d["files"]}, actual)
        self.execute(d)
        self.assertTrue(all((self.root / p).is_file() for p in actual))
        again = self.post("scan", all=True, rules={"date": 10})
        self.assertEqual({f["dst"] for f in again["files"]}, actual)
        self.assertTrue(all(f["action"] == "stay" for f in again["files"]))

    def test_ai_subtopics_follow_primary_rule_and_manual_target(self):
        self.add("付款.txt")
        d = self.post("scan")
        key = d["files"][0]["id"]

        def suggest(d, folders, mode="smart"):
            job = self.post("analyze", d, agent="codex", approved=True, mode=mode, instruction="按争点细分")
            row = dict(
                id=key,
                stage="供应商尽调" if d["business"] == "nonlitigation" else "一审",
                kind="证据",
                party="对方",
                received="2026-12-30",
                submitted="2026-12-28",
                folders=folders,
                reading="仅调整结构" if mode == "refine" else "完整调阅",
            )
            service.agent_result(
                self.db,
                1,
                job["id"],
                job["revision"],
                "codex",
                dict(items=[row], business="court", recommendation="kind"),
            )
            return self.finish(job, "preview")

        d = self.post("revise", d, options={"strategy": "party"})
        d = suggest(d, ["一审", "对方当事人材料", "20261228", "支付", "支付", "回单", "付款.txt"])
        self.assertEqual(d["files"][0]["dst"], "一审/对方当事人材料/20261228/支付/回单/付款.txt")
        d = self.post("revise", d, options={"strategy": "time"})
        self.assertEqual(d["files"][0]["dst"], "一审/20261230/支付/回单/付款.txt")
        d = self.post("revise", d, options={"business": "arbitration", "strategy": "kind"})
        topics = ["商场", "甲标段", "装修", "争点一", "支付", "对账", "附件", "回单"]
        d = suggest(d, topics)
        self.assertEqual(d["files"][0]["dst"], "证据/仲裁证据/" + "/".join(topics) + "/付款.txt")
        d = self.post("revise", d, options={"business": "nonlitigation", "subtype": "专项尽调"})
        d = suggest(d, ["争议款项", "支付凭证"])
        self.assertEqual(d["files"][0]["dst"], "供应商尽调/证据/争议款项/支付凭证/付款.txt")
        manual = "手工/" + "/".join(topics) + "/另存.txt"
        d = self.post("revise", d, ids=[key], fields={"override": manual})
        d = suggest(d, ["其他建议"], "refine")
        self.assertEqual(d["files"][0]["dst"], manual)
        self.execute(d)
        self.assertTrue((self.root / manual).is_file())

    def test_file_and_directory_collision_blocks_both_before_writes(self):
        one, two = self.add("甲.txt"), self.add("乙.txt")
        d = self.post("scan")
        for key, target in zip([f["id"] for f in d["files"]], ["专题/A.txt", "专题/a.TXT/附件/乙.txt"]):
            d = self.post("revise", d, ids=[key], fields={"override": target})
        self.assertTrue(all("重名" in f["issue"] for f in d["files"]))
        self.post("execute", d, confirmed=True, expected=409)
        self.assertTrue(one.is_file() and two.is_file() and not (self.root / "专题").exists())

    def test_volume_path_limit_is_checked_before_creating_layers(self):
        src = self.add("原件.txt")
        target = "第一组/甲标段/附件/原件.txt"
        d = self.post("scan")
        with patch.object(os, "pathconf", create=True, return_value=len(os.fsencode(self.root / target))):
            d = self.post("revise", d, ids=[d["files"][0]["id"]], fields={"override": target})
        self.assertIn("路径过长", d["files"][0]["issue"])
        self.post("execute", d, confirmed=True, expected=409)
        self.assertTrue(src.is_file() and not (self.root / "第一组").exists())

    def test_untrusted_ai_cannot_commit_or_invent_paths(self):
        with self.db() as c:
            c.execute("UPDATE case_manager_cases SET current_stage='仲裁' WHERE id=1")
        self.add("仲裁申请书.txt")
        d = self.post("scan")
        self.assertEqual(d["business"], "arbitration")
        job = self.post("analyze", d, agent="codex", approved=True, mode="smart")
        with self.assertRaises(HTTPException):
            service.agent_request(self.db, 1, job["id"], job["revision"], "kimi")
        item = dict(id=d["files"][0]["id"], stage="仲裁", kind="证据")
        for row in [
            dict(item, folders=[".."]),
            dict(item, folders=["A/B"]),
            dict(item, folders=["专题", "A\\B"]),
            dict(item, folders=["专题", "NUL"]),
            dict(item, folders=["专题", "APEX案卷归档"]),
            dict(item, folders=[str(i) for i in range(9)]),
            dict(item, stage=[]),
            dict(item, kind=" / "),
            dict(item, action="move"),
            dict(item, id="other"),
        ]:
            with self.assertRaises(HTTPException):
                service.agent_result(
                    self.db,
                    1,
                    job["id"],
                    job["revision"],
                    "codex",
                    dict(items=[row], business="court", recommendation="party"),
                )
        with self.assertRaises(HTTPException):
            plan.parse('{"items":[],"items": []}')
        self.post("stop", job)
        with self.assertRaises(HTTPException):
            service.agent_result(
                self.db,
                1,
                job["id"],
                job["revision"],
                "codex",
                dict(items=[item], business="court", recommendation="time"),
            )
        self.assertEqual(self.views()["items"], [])

    def test_copy_disconnection_is_not_original_and_no_second_copy(self):
        src = self.add("20261201一审通知.txt")
        out = self.home / "独立目录"
        out.mkdir()
        with patch.object(service, "select_folder", return_value=out):
            token = self.post("pick", kind="copy")["token"]
        d = self.execute(self.post("scan", copy_token=token))
        with patch.object(service, "has_opener", return_value=True), patch.object(service, "run") as opened:
            self.post("open-folder", d, path=str(self.root))
            opened.assert_called_once_with(["open", str(out)], check=True, timeout=15)
        self.post("history", d, action="cleanup", confirmed=True, expected=409)
        view = self.views()
        old = out / view["items"][0]["path"]
        self.assertEqual(old.read_bytes(), src.read_bytes())
        self.assertTrue(view["targets"][0]["copy"])
        again = self.post("scan", copy_token=token)
        self.assertTrue(again["files"][0]["keep"])
        old.write_text("手工改过")
        self.assertFalse(self.views()["items"][0]["available"])
        self.finish(self.post("history", d, action="undo", confirmed=True), "partial")
        self.assertEqual(old.read_text(), "手工改过")
        self.assertEqual(src.read_text(), "示例内容")

    def test_old_result_folder_and_explicit_cleanup_preserve_other_directories(self):
        src = self.add("旧材料/20261230证据.txt")
        keep = self.add("待核/手工保留.bin")
        empty = self.root / "原有空目录"
        empty.mkdir()
        d = self.post("scan")
        self.post("open-folder", d, expected=409)
        with patch.object(service.disk, "cleanup"):
            d = self.execute(d)
        self.assertEqual(self.client.get(BASE + "home?brief=true").json(),
                         {"last_view": {"id": d["id"], "target": "original"}})
        self.assertEqual(d["layout_check"]["changed"], [])
        self.assertIn("原有空目录", dict(d["layout_check"]["folders"]))
        self.assertIn("重新检查清理", dict(d["layout_check"]["folders"])["旧材料"])
        self.assertIn("保留", dict(d["layout_check"]["folders"])["原有空目录"])
        with self.db() as c:
            c.execute("""UPDATE folder_organizer_batches
                         SET parents=json_set(parents,'$.":removed"',json('{}')) WHERE batch_id=?""", (d["id"],))
        self.assertTrue(src.parent.is_dir())
        with patch.object(service, "has_opener", return_value=True), patch.object(service, "run") as opened:
            self.post("open-folder", d, path=str(self.home))
            opened.assert_called_once_with(["open", str(self.root)], check=True, timeout=15)
            self.post("open-folder", dict(d, revision=0), expected=409)
            opened.assert_called_once()
        self.post("history", d, action="cleanup", expected=409)
        d = self.finish(self.post("history", d, action="rebuild", confirmed=True))
        self.assertTrue(src.parent.is_dir())
        d = self.finish(self.post("history", d, action="cleanup", confirmed=True))
        self.assertEqual(d["cleaned"], 1)
        self.assertEqual(d["cleanup_version"], 2)
        self.assertNotIn("旧材料", dict(d["layout_check"]["folders"]))
        self.assertFalse(src.parent.exists())
        self.assertTrue(empty.is_dir())
        self.assertTrue(keep.is_file())
        self.post("history", d, action="cleanup", confirmed=True, expected=409)
        self.finish(self.post("history", d, action="undo", confirmed=True), "undone")
        self.assertIsNone(self.client.get(BASE + "home?brief=true").json()["last_view"])
        self.assertEqual(src.read_text(), "示例内容")
        self.assertEqual(self.calls, [])

    def test_newer_batch_protects_same_file_and_manual_tags(self):
        self.add("20261230证据.txt")
        first = self.execute(self.post("scan"))
        v = self.views()
        key = v["items"][0]["id"]
        self.post(
            "views/edit",
            target="original",
            ids=[key],
            action="add",
            field="stages",
            value="执行",
            revision=v["revision"],
        )
        self.add("20261231新增.txt")
        next_batch = self.execute(self.post("scan", all=True))
        self.assertIn("执行", next(x for x in self.views()["items"] if x["id"] == key)["stages"])
        self.post("history", first, action="undo", confirmed=True, expected=409)
        self.finish(self.post("history", next_batch, action="undo", confirmed=True), "undone")
        self.finish(self.post("history", first, action="undo", confirmed=True), "undone")

    def test_projection_failure_replayed_without_repeating_move_or_ai(self):
        src = self.add("20261212文书.txt")
        d = self.post("scan")
        with (
            patch.object(service.views, "publish", side_effect=OSError("fixture")),
            self.assertLogs(service.logger),
        ):
            d = self.finish(self.post("execute", d, confirmed=True), "interrupted")
        self.assertFalse(src.exists())
        self.assertFalse(self.views()["items"])
        with patch.object(service.disk, "execute", side_effect=AssertionError):
            self.finish(self.post("history", d, action="rebuild", confirmed=True))
        self.assertTrue(self.views()["items"][0]["available"])
        self.assertFalse(self.calls)

    def test_same_name_conflicts_parent_replacement_and_foreign_peer(self):
        first = self.add("甲/20261210证据.txt")
        self.add("乙/20261210证据.txt")
        d = self.post("scan")
        self.assertTrue(all(f["issue"] for f in d["files"]))
        self.post("execute", d, confirmed=True, expected=409)
        d = self.post("scan", paths=["甲/"])
        first.parent.rename(self.root / "旧甲")
        first.parent.mkdir()
        (self.root / "旧甲" / first.name).rename(first)
        self.post("execute", d, confirmed=True, expected=409)
        self.assertEqual(
            self.client.get(BASE + "home", headers={"X-Forwarded-For": "localhost"}).status_code, 403
        )
        with self.db() as c:
            c.execute(
                "INSERT INTO case_manager_folder_bindings(case_id,real_path,folder_path,device_id,inode,created_at,updated_at) "
                "SELECT 2,real_path,folder_path,device_id,inode,created_at,updated_at FROM case_manager_folder_bindings"
            )
        self.post("scan", expected=409)

    def test_nonlitigation_combo_and_recommendation_from_confirmed_case(self):
        ctx = dict(current_stage="", title="合同审查")
        self.assertEqual(plan.business(ctx, "仅有仲裁条款")[0], "nonlitigation")
        with self.db() as c:
            c.execute("UPDATE case_manager_cases SET current_stage='',title='合同审查' WHERE id=1")
        self.add("20261230合同审查修订稿.txt")
        d = self.post("scan")
        self.assertEqual(d["business"], "nonlitigation")
        self.assertIn("历次修订稿", d["files"][0]["dst"])
        d = self.post("revise", d, options={"business": "court", "strategy": "party"})
        self.assertEqual(d["files"][0]["action"], "review")
        d = self.post("revise", d, ids=[d["files"][0]["id"]], fields={"stage": "一审", "party": "我方"})
        self.execute(d)
        other = self.home / "第二案"
        other.mkdir()
        ca.bind_case_folder(self.db, 2, str(other), other, other.stat())
        response = self.client.post(BASE.replace("cases/1", "cases/2") + "scan", json={})
        self.assertEqual(response.json()["strategy"], "party")

    @unittest.skipUnless(os.getenv("STELLA_RUN_BROWSER_TESTS") == "1", "opt-in packaged browser")
    def test_browser_case_hub_to_real_preview_and_undo(self):
        from playwright.sync_api import sync_playwright

        src = self.add("结算书.txt")
        errors = []

        def serve(route):
            req = route.request
            url = urlsplit(req.url)
            if url.path == "/case-workflows":
                return route.fulfill(path=FRONTEND / "case-workflows.html", content_type="text/html")
            if url.path == "/case-files":
                return route.fulfill(path=FRONTEND / "case-files.html", content_type="text/html")
            if url.path.endswith("/folder-binding"):
                return route.fulfill(json={"bound": True, "real_path": str(self.root)})
            if url.path.endswith("/local-files/list"):
                return route.fulfill(json={"path": "", "items": []})
            if url.path.startswith("/static/"):
                path = FRONTEND / url.path[8:]
                if path.is_file() and path.resolve().is_relative_to(FRONTEND):
                    return route.fulfill(path=path)
            if url.path.startswith(BASE):
                response = self.client.request(
                    req.method,
                    url.path + "?" + url.query,
                    json=req.post_data_json if req.method == "POST" else None,
                )
                return route.fulfill(status=response.status_code, content_type=response.headers["content-type"], body=response.content)
            if url.path == "/api/case-workflows/cases/1":
                return route.fulfill(json={"id": 1, "title": "示例工程案"})
            return route.fulfill(json={"items": [], "tasks": [], "models": []})

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(
                viewport={"width": 1320, "height": 850}, service_workers="block", reduced_motion="reduce"
            )
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/*", serve)
            page.set_default_timeout(6500)
            page.goto("http://127.0.0.1/case-workflows?case_id=1&mode=fact")
            page.locator("#caseTitleName").get_by_text("示例工程案").wait_for()
            page.locator("#organizeCase").click()

            def click(action):
                page.locator('[data-cmd="' + action + '"]').click()

            click("scan")
            page.locator(".org-file").wait_for()
            click("scope")
            click("scopeNone")
            page.locator(".org-select .apf-check").first.check()
            click("scopeSave")
            page.locator(".org-select").wait_for(state="detached")
            if os.getenv("STELLA_UI_CAPTURE"):
                page.screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"]) / "organizer.png"))
            click("analyze")
            click("send:smart")
            page.locator(".org-folder").get_by_text("鉴定程序/20261230").wait_for()
            self.assertTrue(src.exists())
            page.locator(".org-file").click()
            self.assertEqual(page.locator(".org-pages pre").text_content(), src.read_text())
            page.locator('.org-reader [data-cmd^="edit:"]').click()
            page.locator('[data-key="received"]').click()
            page.locator('#apexDatePicker .adp-day[data-value="2026-12-31"]').click()
            page.locator('[data-cmd^="save:"]').click()
            page.locator(".org-folder").get_by_text("鉴定程序/20261231").wait_for()
            click("close")
            page.locator("#organizeCase").click()
            page.locator(".org-history").first.click()
            page.locator(".org-folder").get_by_text("鉴定程序/20261231").wait_for()
            for width in (390, 1150):
                page.set_viewport_size({"width": width, "height": 820})
                self.assertTrue(page.locator(".org-main").evaluate("(el)=>el.scrollWidth<=el.clientWidth+2"))
                if os.getenv("STELLA_UI_CAPTURE"):
                    page.screenshot(path=str(Path(os.environ["STELLA_UI_CAPTURE"]) / f"organizer-{width}.png"))
            click("apply")
            click("confirm:apply")
            manager = page.frame_locator(".org-manager iframe")
            manager.locator("[data-view=kinds][aria-pressed=true]").wait_for()
            manager.locator("#cfvFiles .apf-open").first.wait_for()
            manager.locator("#cfvHistory").click()
            manager.locator("[data-cmd=undo]").click()
            self.assertFalse(src.exists())
            manager.locator('[data-cmd="confirm:undo"]').click()
            manager.locator(".org-side h3").get_by_text("已撤销").wait_for()
            self.assertTrue(src.exists())
            self.assertEqual(errors, [])
            browser.close()
