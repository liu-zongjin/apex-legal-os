"""End-to-end organizer view routes, using only a temporary local case."""

import io
import sqlite3
import tempfile
import time
import unittest
import zipfile
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import case_automation, folder_organizer as organizer
from backend import folder_organizer_store as store
from backend import folder_organizer_views as views


BASE = "/api/case-manager/cases/7/organizer/"
VIEWS = BASE + "views"


class OrganizerClassification(unittest.TestCase):
    def test_existing_views_use_confirmed_directory_without_inventing_a_filing_or_receipt(self):
        row = dict(id="a", path="一审/20260304 星海湾证据册/财务统计表_0318更新.xlsx", source="原件.xlsx",
                   version=["1", "2", 12, 0], parties=["来源待核"], kinds=["其他材料"], specials=[],
                   manual=[], stages=["阶段待核"], events=[dict(date="2026-03-04", label="收件", estimated=True)])
        view = dict(items={"a": row}, undo=[])
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript("""
                CREATE TABLE case_manager_parties(case_id,role,name);
                INSERT INTO case_manager_parties VALUES(7,'被告','样本市星海湾建筑有限公司'),(8,'原告','星海湾发展有限公司');
                CREATE TABLE case_manager_hearings(case_id,reminder_type,hearing_at);
                INSERT INTO case_manager_hearings VALUES(7,'开庭','2026-05-16 10:00');
            """)
            ctx = views.facets.context(db, 7, view)
            linked = views.facets.project(row, ctx)
            self.assertEqual(linked["links"], ["被告 · 样本市星海湾建筑有限公司"])
            self.assertEqual(linked["stages"], ["一审"])
            self.assertEqual(linked["kinds"], ["测算与对账统计"])
            self.assertEqual(linked["specials"], [])
            self.assertEqual([e["date"] for e in linked["events"]], ["2026-03-18"])
            self.assertTrue(linked["events"][0]["marker"] and linked["events"][0]["estimated"])
            self.assertEqual(row["parties"], ["来源待核"])
            views.edit(view, dict(action="remove", field="links", ids=["a"], value=linked["links"][0]), ctx)
            self.assertFalse(views.facets.project(row, ctx)["links"])
            views.edit(view, dict(action="undo"))
            self.assertEqual(views.facets.project(row, ctx), linked)
            views.edit(view, dict(action="add", field="kinds", ids=["a"], value="附件"), ctx)
            self.assertEqual(views.facets.project(row, ctx)["kinds"], ["测算与对账统计", "附件"])
            views.edit(view, dict(action="undo"))
            self.assertEqual(row["kinds"], ["其他材料"])
            db.execute("INSERT INTO case_manager_parties VALUES(7,'原告','星海湾发展有限公司')")
            self.assertFalse(views.facets.project(row, views.facets.context(db, 7, view))["links"])
        row["path"] = "二审/20260304 管辖权异议/裁定书.pdf"
        special = views.facets.project(row, ctx)
        self.assertEqual(special["specials"], ["管辖权异议"])
        self.assertEqual(special["events"], [])
        row["path"] = "一审/20260304 传票/开庭传票（05-16上午）.pdf"
        self.assertEqual(views.facets.project(row, ctx)["events"][0]["date"], "2026-05-16")
        row["path"] = "开庭传票（2025年5月16日）.pdf"
        self.assertEqual([e["date"] for e in views.facets.project(row, ctx)["events"]], ["2025-05-16"])
        row["path"] = "另案参考/星海湾证据册/材料_0230.pdf"
        self.assertFalse(views.facets.project(row, ctx)["links"])
        self.assertFalse(views.facets.project(row, ctx)["events"])

    def test_monthly_reports_have_no_fictitious_day_in_saved_views(self):
        row = dict(path="一审/证据册/2026年11月报表.xlsx", source="2026年11月报表.xlsx",
                   version=["1", "2", 12, 0], parties=[], kinds=["证据"], specials=[], stages=["一审"],
                   basis="local", events=[dict(date="2026-01-01", label="材料标注日期", estimated=True)])
        with closing(sqlite3.connect(":memory:")) as db:
            ctx = views.facets.context(db, 7, dict(items={"a": row}))
        self.assertFalse(views.facets.project(row, ctx)["events"])
        row["events"] = [dict(date="2026-01-01", label="提交", estimated=False)]
        self.assertEqual(views.facets.project(row, ctx)["events"], row["events"])
        row.update(path="一审/2026-11收件/汇总.xlsx", events=[dict(date="2026-01-01", label="收件", estimated=True)])
        self.assertFalse(views.facets.project(row, ctx)["events"])
        row["confirmed_fields"] = ["received"]
        self.assertEqual(views.facets.project(row, ctx)["events"], row["events"])

    def test_directory_order_beats_nested_counts_and_free_text(self):
        # Reference folders and live inventories must give the same votes regardless
        # of traversal order. A date caption cannot also vote for parties or kinds.
        directories = [
            "示例/一审/我方当事人材料/20261230 对方提交证据",
            "示例/一审/我方当事人材料/20261231 补充法律文书",
            "示例/二审/被申请人/20270101",
            "示例/追加被告",
            "示例/补充提交申请人证据",
        ]
        expected = {"party": 2, "event": 2, "date": 1}
        self.assertEqual(store.patterns(reversed(directories)), expected)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for folder in directories:
                (root / folder).mkdir(parents=True)
            self.assertEqual(store.reference(root)["rules"], expected)
        self.assertEqual(
            store.patterns(["一审/20261230/我方", "一审/20261230/对方", "二审/20261231 被告提交证据"]),
            {"time": 2, "date": 1, "event": 1},
        )
        self.assertEqual(
            store.patterns(["证据/一审证据/原告", "证据/二审证据/被告", "法律文书", "20260230 被告"]),
            {"kind": 2},
        )

    def test_only_verified_current_labels_and_explicit_legacy_edits_are_restored(self):
        row = dict(
            id="key",
            src="匿名.pdf",
            dst="已归档/匿名.pdf",
            stage="一审、二审",
            party="甲",
            special="鉴定程序",
            kind="证据",
            received="2026-06-03",
            submitted="2026-06-01",
            event="首次提交",
            group="初次",
            estimated=True,
            received_estimated=False,
            submitted_estimated=True,
            date_conflict=False,
            basis="ai",
            events=[dict(date="2026-06-07", label="转交", estimated=False)],
            reason="不应沿用的旧路径或备注",
            override="已归档/匿名.pdf",
        )
        version = ["1", "2", 100, 123]
        data = dict(id="batch", copy=None, classification_version=store.CLASSIFICATION_VERSION)
        prior = views.mapping(data, row, version, None)

        def restored():
            f = dict(src="外部改名.pdf", version=version)
            store.restore_mappings([f], {"items": {"key": prior}})
            self.assertFalse({"src", "dst", "version", "override", "reason"} & f["prior_labels"].keys())
            f.update(party="丙", stage="执行")
            store.restore_labels(f)
            self.assertNotIn("prior_labels", f)
            return f

        current = restored()
        for field in ("stage", "party", "kind", "special", "events", "basis", *store.TIMELINE_FIELDS):
            self.assertEqual(current[field], row[field])
        self.assertNotEqual(current["reason"], row["reason"])
        prior.update(manual=["parties", "specials"], parties=["甲", "乙"], specials=[])
        edited = restored()
        self.assertEqual(edited["manual_labels"], {"party": "甲、乙", "special": ""})
        self.assertEqual(edited["basis"], "manual")
        prior.pop("classification_version")
        old = restored()
        self.assertEqual((old["stage"], old["party"], old["special"]), ("执行", "甲、乙", ""))
        self.assertNotIn("events", old)
        changed = dict(src=prior["path"], version=["1", "2", 101, 456])
        store.restore_mappings([changed], {"items": {"key": prior}})
        self.assertTrue(changed["uncertain"])
        self.assertNotIn("prior_labels", changed)
        self.assertNotIn("manual_labels", changed)


class OrganizerViews(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.home = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.root = self.home / "匿名案卷"
        self.copy = self.home / "独立副本"
        self.root.mkdir()
        self.copy.mkdir()
        for letter in "ABC":
            (self.root / f"{letter}.txt").write_text(f"样例{letter}", encoding="utf-8")
        with self.db() as conn:
            conn.executescript("""
                CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT);
                INSERT INTO case_manager_cases VALUES(7,'示例一审');
            """)
        case_automation.ensure_case_automation_schema(self.db)
        case_automation.bind_case_folder(self.db, 7, str(self.root), self.root, self.root.stat())
        app = FastAPI()
        organizer.register(
            app, self.db, models=lambda: {}, parse_file=None, call_ai=None, require_action=lambda request: None
        )
        self.client = stack.enter_context(TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 4242)))

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.home / "fixture.db")) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            yield conn

    def post(self, route, **body):
        res = self.client.post(BASE + route, json=body)
        self.assertEqual(res.status_code, 200, res.text[:500])
        return res.json()

    def catalog(self, target="original"):
        res = self.client.get(VIEWS, params={"target": target})
        self.assertEqual(res.status_code, 200, res.text[:500])
        return res.json()

    def organize(self, copy=False):
        options = {}
        if copy:
            with patch.object(organizer, "select_folder", return_value=self.copy):
                options["copy_token"] = self.post("pick", kind="copy")["token"]
        draft = self.post("scan", **options)
        self.assertEqual(len(draft["files"]), 3)
        self.assertEqual(self.catalog(draft["target"])["items"], [])
        self.ids = {Path(f["src"]).stem: f["id"] for f in draft["files"]}
        for key, party in zip("ABC", ("甲、乙", "甲", "乙")):
            fields = dict(party=party, override=f"已整理/{key}.txt")
            if key == "A":
                fields.update(received="2026-12-30", submitted="2026-12-30", event="鉴定")
            draft = self.post(
                "revise", draft_id=draft["id"], revision=draft["revision"], ids=[self.ids[key]], fields=fields
            )
        self.assertEqual(self.catalog(draft["target"])["items"], [])
        draft = self.finish("execute", draft, "complete")
        self.assertEqual({f["result"] for f in draft["files"]}, {"copied" if copy else "moved"})
        return draft["target"]

    def finish(self, route, draft, expected, **options):
        draft = self.post(route, draft_id=draft["id"], revision=draft["revision"], confirmed=True, **options)
        deadline = time.monotonic() + 10
        while draft["running"] and time.monotonic() < deadline:
            time.sleep(0.02)
            draft = self.client.get(BASE + "draft", params={"draft_id": draft["id"]}).json()
        self.assertEqual(draft["state"], expected, draft["error"])
        return draft

    def test_full_reorganization_preserves_labels_events_and_manual_tags_through_undo(self):
        self.organize()
        first = self.catalog()
        edited = self.post(
            "views/edit",
            target="original",
            ids=[self.ids["A"]],
            field="parties",
            revision=first["revision"],
            action="replace",
            previous="甲",
            value="丙",
        )
        draft = self.post("scan", all=True)
        a = next(row for row in draft["files"] if row["id"] == self.ids["A"])
        self.assertEqual((a["party"], a["received"], a["submitted"]), ("丙、乙", "2026-12-30", "2026-12-30"))
        self.assertEqual(
            a["manual_labels"], dict(party="丙、乙", received="2026-12-30", submitted="2026-12-30", event="鉴定")
        )
        self.assertEqual(a["event"], "鉴定")
        for key, path in (("A", "已整理/A.txt"), ("B", "新卷/B.txt")):
            draft = self.post(
                "revise",
                draft_id=draft["id"],
                revision=draft["revision"],
                ids=[self.ids[key]],
                fields={"override": path},
            )
        done = self.finish("execute", draft, "complete")
        results = {row["id"]: row["result"] for row in done["files"]}
        self.assertEqual([results[self.ids[k]] for k in "ABC"], ["stay", "moved", "review"])
        before = {row["id"]: row for row in edited["items"]}
        after = {row["id"]: row for row in self.catalog()["items"]}
        self.assertEqual(before[self.ids["A"]], after[self.ids["A"]])
        self.assertEqual(after[self.ids["B"]]["path"], "新卷/B.txt")
        for key in before:
            for field in (*store.FIELDS, "events"):
                self.assertEqual(after[key][field], before[key][field])
        self.finish("history", done, "undone", action="undo")
        self.assertEqual({row["id"]: row for row in self.catalog()["items"]}, before)

    def test_new_manual_correction_wins_until_undo_and_later_view_edits_survive(self):
        self.organize()
        key = self.ids["A"]
        self.post(
            "views/edit",
            target="original",
            ids=[key],
            revision=self.catalog()["revision"],
            field="parties",
            action="replace",
            previous="甲",
            value="丙",
        )
        second = self.post("scan", all=True)
        second = self.post(
            "revise",
            draft_id=second["id"],
            revision=second["revision"],
            ids=[key],
            fields=dict(party="丁", received="2026-12-31", override="新卷/A.txt"),
        )
        done = self.finish("execute", second, "complete")
        current = self.catalog()
        self.assertEqual(next(row for row in current["items"] if row["id"] == key)["parties"], ["丁"])
        self.post(
            "views/edit",
            target="original",
            ids=[key],
            revision=current["revision"],
            field="specials",
            action="add",
            value="保全材料",
        )
        self.finish("history", done, "undone", action="undo")
        restored = next(row for row in self.post("scan", all=True)["files"] if row["id"] == key)
        self.assertEqual(restored["src"], "已整理/A.txt")
        self.assertEqual(
            restored["manual_labels"],
            dict(
                party="丙、乙",
                special="保全材料",
                event="鉴定",
                received="2026-12-30",
                submitted="2026-12-30",
            ),
        )

    def test_work_products_with_pinned_default_name_are_not_materials(self):
        folder = self.root / "#Stella办案工作成果"
        folder.mkdir(exist_ok=True)
        (folder / "内部底稿.txt").write_text("不能加入清单", encoding="utf-8")
        draft = self.post("scan", all=True)
        self.assertEqual({f["src"] for f in draft["files"]}, {"A.txt", "B.txt", "C.txt"})
        self.assertIn(folder.name, {path for path, _ in draft["skipped"]})

    def test_refresh_follows_only_identity_not_name_after_external_move(self):
        self.organize()
        original = self.root / "已整理/A.txt"
        original.rename(self.root / "手动改名.txt")
        original.write_text("替代件", encoding="utf-8")
        (self.root / "已整理/B.txt").write_text("内容有变化", encoding="utf-8")
        before = self.catalog()
        self.assertFalse(next(i for i in before["items"] if i["id"] == self.ids["A"])["available"])
        after = self.post("views/refresh", target="original", revision=before["revision"])
        indexed = {i["id"]: i for i in after["items"]}
        self.assertEqual(indexed[self.ids["A"]]["path"], "手动改名.txt")
        self.assertEqual(indexed[self.ids["A"]]["parties"], ["甲", "乙"])
        self.assertFalse(indexed[self.ids["B"]]["available"])
        self.assertEqual(original.read_text(encoding="utf-8"), "替代件")

    def test_confirmed_memberships_events_and_deduplicated_selection(self):
        empty = self.catalog()
        self.assertEqual((empty["items"], empty["targets"], empty["target"]), ([], [], ""))
        self.organize()
        data = self.catalog()
        self.assertEqual(len(data["items"]), 3)
        for party, keys in [("甲", "AB"), ("乙", "AC")]:
            actual = {x["id"] for x in data["items"] if party in x["parties"]}
            self.assertEqual(actual, {self.ids[k] for k in keys})
        day = [(x["id"], e["label"]) for x in data["items"] for e in x["events"] if e["date"] == "2026-12-30"]
        self.assertEqual({key for key, _ in day}, {self.ids["A"]})
        self.assertEqual(len(set(day)), 2)
        self.check_actions("original", self.root)

    def check_actions(self, target, directory):
        item = dict(target=target, id=self.ids["A"])
        data = self.catalog(target)
        path = "已整理/A.txt"
        selection = dict(target=target, revision=data["revision"], ids=[item["id"]] * 2)
        preview = self.client.get(VIEWS + "/preview", params=item)
        self.assertEqual(preview.json()["content"], "样例A")
        archive = self.client.post(VIEWS + "/export", json=selection)
        self.assertEqual(archive.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(archive.content)) as zipped:
            self.assertEqual(zipped.namelist(), [path])
            self.assertEqual(zipped.read(path).decode("utf-8"), "样例A")
        with patch.object(views, "has_opener", return_value=True), patch.object(views, "run") as opened:
            for action in ("open", "reveal"):
                self.assertTrue(self.post("views/" + action, **item)["ok"])
                self.assertEqual(Path(opened.call_args.args[0][-1]), directory / path)
            self.assertEqual(opened.call_count, 2)
        if target == "original":
            self.assertEqual(
                self.post("views/selection", **selection)["files"],
                [dict(id=item["id"], name="A.txt", path=path, ai_supported=True)],
            )
        else:
            self.assertTrue(all(not x["ai_supported"] for x in data["items"]))
            self.assertEqual(self.client.post(VIEWS + "/selection", json=selection).status_code, 400)

    def test_copy_is_separate_and_missing_copy_does_not_mask_original(self):
        target = self.organize(copy=True)
        self.assertEqual(len(list(self.root.glob("*.txt"))), 3)
        self.check_actions(target, self.copy)
        self.organize()
        self.copy.rename(self.home / "已移走的副本")
        missing = self.catalog(target)
        self.assertTrue(missing["error"])
        self.assertEqual({x["id"] for x in missing["targets"]}, {"original", target})
        self.assertEqual(len(missing["items"]), 3)
        self.assertTrue(all(not x["available"] for x in missing["items"]))
        original = self.catalog()
        self.assertFalse(original["error"])
        self.assertTrue(all(x["available"] for x in original["items"]))

    def test_batch_edits_require_current_revision_and_never_move_files(self):
        self.organize()
        originals = {p: (p.stat().st_ino, p.read_bytes()) for p in self.root.rglob("*.txt")}
        data = self.catalog()
        keys = [self.ids[k] for k in "ABA"]
        args = dict(target="original", ids=keys, field="parties")
        revision = data["revision"]
        replaced = self.post("views/edit", **args, revision=revision, action="replace", previous="甲", value="丙")
        self.assertTrue(replaced["can_undo"])
        self.assertEqual(
            {r["name"]: r["parties"] for r in replaced["items"]},
            {"A.txt": ["丙", "乙"], "B.txt": ["丙"], "C.txt": ["乙"]},
        )
        stale = dict(target="original", revision=revision, action="undo")
        self.assertEqual(self.client.post(VIEWS + "/edit", json=stale).status_code, 409)
        restored = self.post("views/edit", target="original", revision=replaced["revision"], action="undo")
        self.assertEqual(restored["items"], data["items"])
        added = self.post("views/edit", **args, revision=restored["revision"], action="add", value="共同")
        self.assertEqual(sum(row["parties"].count("共同") for row in added["items"]), 2)
        removed = self.post("views/edit", **args, revision=added["revision"], action="remove", value="共同")
        self.assertEqual(removed["items"], data["items"])
        self.assertEqual({p: (p.stat().st_ino, p.read_bytes()) for p in self.root.rglob("*.txt")}, originals)

    def test_changed_file_blocks_actions_and_entire_mixed_selection(self):
        self.organize()
        (self.root / "已整理/A.txt").write_text("已变更的同名样例", encoding="utf-8")
        data = self.catalog()
        self.assertEqual({x["name"] for x in data["items"] if not x["available"]}, {"A.txt"})
        selected = dict(target="original", ids=[self.ids[k] for k in "BA"], revision=data["revision"])
        for route in ("/selection", "/export"):
            self.assertEqual(self.client.post(VIEWS + route, json=selected).status_code, 409)
        item = dict(target="original", id=self.ids["A"])
        for route in ("/preview", "/content"):
            self.assertEqual(self.client.get(VIEWS + route, params=item).status_code, 409)
        with patch.object(views, "run") as opened:
            for route in ("/open", "/reveal"):
                self.assertEqual(self.client.post(VIEWS + route, json=item).status_code, 409)
            opened.assert_not_called()


if __name__ == "__main__":
    unittest.main()
