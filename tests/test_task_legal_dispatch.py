"""Exercise task-scoped legal tools through the real routes with synthetic clients."""
import json
import time
import unittest
from unittest.mock import patch

from backend import workbuddy_tasks
from backend.ask_export_rendering import WORD_LAYOUTS, render_docx
from tests import test_kimi_tasks, test_workbuddy_connector, test_workbuddy_tasks


SEARCH = dict(action="search_laws", query="示例条例", page=1)
VERIFY = dict(action="verify_article", article_id=8, quote="出具验收记录")
PREVIEW = dict(action="preview_draft", text="# 匿名分析\n\n第一项结论待核。")


def render(data, layout):
    return render_docx(data, layout, resolve_layout=WORD_LAYOUTS.__getitem__)


def seed(fixture):
    with fixture.get_db() as db:
        db.executescript("""
            CREATE TABLE national_law_articles(article_id INTEGER PRIMARY KEY, official_title TEXT,
                issuer TEXT, status_label TEXT, effective_at TEXT, last_checked_at TEXT);
            INSERT INTO national_law_articles VALUES (8,'示例条例','示例机关','测试状态','2098-10-01','2099-01-01');
            UPDATE articles SET title='示例条例', content='验收后出具验收记录。' WHERE id=8;
            INSERT INTO articles(id,title,content) VALUES(9,'未命中文章','另案出具验收记录。');
        """)


class WorkBuddyLegalDispatch(unittest.TestCase):
    def setUp(self):
        self.bridge = test_workbuddy_tasks.HandoffTests()
        self.addCleanup(self.bridge.doCleanups)
        with patch.object(test_workbuddy_connector.WorkBuddyConnectorTests, "render_study", staticmethod(render)):
            self.bridge.setUp()
        self.app = self.bridge.app
        seed(self.app)

    def action(self, key, args, status=200):
        response = self.bridge.call("stella_read_task", dict(args, task_id=key))
        self.assertEqual(response.status_code, status, response.text[:300])
        return response.json()

    def test_require_claim_then_bind_law_matches_to_this_task_until_expiry(self):
        self.app.enable(knowledge=True, article_details=True)
        key = self.bridge.prepare("custom", text="核对法规")
        self.action(key, SEARCH, 409)
        self.bridge.read(key)
        self.action(key, VERIFY, 403)
        hit, = self.action(key, SEARCH)["items"]
        self.assertEqual(hit["article_id"], 8)
        self.assertNotIn("验收", str(hit))
        self.assertTrue(self.action(key, VERIFY)["matched"])
        self.assertFalse(self.action(key, dict(VERIFY, case_number="（2099）粤01民终1号"))["matched"])
        self.action(key, dict(VERIFY, article_id=9), 403)
        self.action(key, dict(VERIFY, text="不相干参数"), 422)
        self.assertEqual(self.action(key, PREVIEW)["preview"], "structure")
        other = self.bridge.prepare("custom", text="另一个任务")
        self.bridge.read(other)
        self.action(other, VERIFY, 403)
        with patch.object(workbuddy_tasks, "time", wraps=time) as clock:
            clock.monotonic.return_value = time.monotonic() + workbuddy_tasks.LIFETIME + 1
            self.action(key, VERIFY, 404)
        self.app.action.assert_not_called()

    def test_knowledge_permission_alone_does_not_grant_full_text_and_preview_is_task_specific(self):
        self.app.enable(knowledge=True, article_details=False, schedule=True)
        key = self.bridge.prepare("research", text="检索示例条例")
        self.bridge.read(key)
        self.assertEqual(self.action(key, SEARCH)["items"][0]["article_id"], 8)
        self.action(key, VERIFY, 403)
        self.assertEqual(self.action(key, PREVIEW)["preview"], "structure")
        today = self.bridge.prepare("today")
        self.bridge.read(today)
        self.action(today, PREVIEW, 403)
        self.app.enable(knowledge=False, article_details=True)
        key = self.bridge.prepare("custom", text="只允许预览")
        self.bridge.read(key)
        self.action(key, SEARCH, 403)
        self.action(key, VERIFY, 403)

    def test_case_only_excludes_library_even_for_authorized_connector(self):
        self.app.enable(knowledge=True, article_details=True, case_materials=True)
        self.bridge.bind_folder()
        (self.app.runtime / "匿名.txt").write_text("本案材料。", encoding="utf-8")
        selection = dict(self.bridge.post("case-scope", case_id=1), paths=["匿名.txt"], case_only=True)
        key = self.bridge.prepare("custom", text="仅查看本案", case_id="1",
                                  case_scope=json.dumps(self.bridge.approve(selection)))
        self.bridge.read(key)
        self.action(key, SEARCH, 403)
        self.action(key, VERIFY, 403)

    def test_study_respects_selected_sources_and_cancellation(self):
        self.app.enable(knowledge=True, article_details=True)
        for source in ("fada", "knowledge"):
            with self.subTest(source=source):
                key = self.bridge.prepare("study", text="核对指定来源",
                                          options=json.dumps(dict(sources=[source], format="标准版")))
                self.bridge.read(key)
                self.assertEqual(self.action(key, PREVIEW)["preview"], "structure")
                if source == "knowledge":
                    self.action(key, SEARCH)
                    self.assertTrue(self.action(key, VERIFY)["matched"])
                else:
                    self.action(key, SEARCH, 403)
                    self.action(key, VERIFY, 403)
                self.bridge.post("cancel", id=key)
                self.action(key, PREVIEW, 409)


class EmbeddedLegalDispatch(unittest.TestCase):
    def test_codex_and_kimi_isolated_tools_use_their_own_task_and_permissions(self):
        bridge = test_kimi_tasks.KimiTests()
        self.addCleanup(bridge.doCleanups)
        with patch.object(test_workbuddy_connector.WorkBuddyConnectorTests, "render_study", staticmethod(render)):
            bridge.setUp()
        seed(bridge.fixture)
        previous = None
        for agent, server in (("codex", bridge.codex), ("kimi", bridge.server)):
            with self.subTest(agent=agent):
                bridge.grant(agent, knowledge=True, article_details=True)
                response = bridge.client.post(f"/api/{agent}/tasks", headers=bridge.headers,
                                              data=dict(kind="custom", text="核对测试文字"))
                self.assertEqual(response.status_code, 200, response.text[:200])
                key = response.json()["id"]
                self.assertTrue(server.responses.get(timeout=3)["success"])  # Fixture auto-claims on turn/start.

                def invoke(args, ok=True, task_id=key):
                    server.tool("stella_read_task", task_id=task_id, **args)
                    result = server.responses.get(timeout=3)
                    self.assertEqual(result["success"], ok, result)
                    if ok:
                        return json.loads(result["contentItems"][0]["text"])

                invoke(VERIFY, False)
                if previous:
                    invoke(SEARCH, False, previous)
                self.assertEqual(invoke(SEARCH)["items"][0]["article_id"], 8)
                self.assertTrue(invoke(VERIFY)["matched"])
                self.assertEqual(invoke(PREVIEW)["preview"], "structure")
                server.tool("stella_submit_task", task_id=key, result="匿名检查完成。")
                self.assertTrue(server.responses.get(timeout=3)["success"])
                server.complete()
                previous = key
