"""Daily selection, with real schema and anonymous local data."""
import datetime
import json
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.database import connect_database
from backend.database_bootstrap import init_db
from backend.recommendations import create_router


class DailyRecommendationsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "daily.db"
        self.db = lambda: connect_database(path, close_on_exit=True)
        init_db(path, self.db)
        self.today = datetime.date.today().isoformat()
        app = FastAPI()
        app.include_router(create_router(self.db))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def add(self, domain="建设工程", days=0, title=None, url=None):
        with self.db() as conn:
            title = title or f"{domain}实务要点 {conn.execute('SELECT COUNT(*) FROM articles').fetchone()[0]}"
            return conn.execute("""
                INSERT INTO articles (title, summary, content, domains, created_at, source_type, source_url)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (title, "实务分析" * 12, "正文" * 800, json.dumps([domain] if domain else []),
                  (datetime.date.today() - datetime.timedelta(days=days)).isoformat(), "url" if url else "file", url)).lastrowid

    def load(self, **params):
        res = self.client.get("/api/recommendations/today", params=params)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def feedback(self, article_id, action):
        res = self.client.post("/api/recommendations/feedback", json={"article_id": article_id, "action": action})
        self.assertEqual(res.status_code, 200, res.text)

    def test_two_full_rounds_even_without_notes_or_varied_topics(self):
        for _ in range(16):
            self.add()
        first = self.load()
        self.assertEqual(first, self.load())
        ids = {item["id"] for item in first["items"]}
        second = self.load(refresh=1, exclude_ids=",".join(map(str, ids)))
        for data in (first, second):
            self.assertEqual([(c["key"], len(c["items"])) for c in data["categories"]],
                             [("must_read", 4), ("related_old", 4)])
            self.assertEqual(data["items"], [item for c in data["categories"] for item in c["items"]])
            self.assertEqual(len({item["id"] for item in data["items"]}), 8)
        self.assertTrue(ids.isdisjoint(item["id"] for item in second["items"]))
        self.assertEqual(self.load(limit=3)["total"], 3)

    def test_active_cases_upcoming_work_and_prior_notes(self):
        active = self.add("执行异议", days=120)
        archived = self.add("税法", days=120)
        extension = self.add("执行异议")
        note = self.add("工程结算", days=160)
        for _ in range(10):
            self.add("公司治理")
        with self.db() as conn:
            for article, status in [(active, "active"), (archived, "archived")]:
                case = conn.execute("""INSERT INTO case_manager_cases(title,source_status,created_at,updated_at)
                    VALUES (?,?,?,?)""", ("匿名案件" + status, status, self.today, self.today)).lastrowid
                project = conn.execute("""INSERT INTO research_projects(case_id,name,created_at,updated_at)
                    VALUES (?,'研究',?,?)""", (case, self.today, self.today)).lastrowid
                conn.execute("INSERT INTO research_project_articles(project_id,article_id,created_at) VALUES (?,?,?)",
                             (project, article, self.today))
                conn.execute("""INSERT INTO case_manager_hearings(case_id,title,hearing_at,created_at,updated_at)
                    VALUES (?,'庭审',?,?,?)""", (case, (datetime.date.today() + datetime.timedelta(days=2)).isoformat(), self.today, self.today))
            conn.execute("INSERT INTO notes(article_id,content,created_at) VALUES (?,'笔记',?)", (note, self.today))
        data = self.load()
        must, old = [c["items"] for c in data["categories"]]
        self.assertEqual(must[0]["id"], active)
        self.assertIn("日程", must[0]["reason"])
        self.assertIn(extension, [i["id"] for i in must])
        self.assertIn(note, [i["id"] for i in old])
        self.assertNotIn("匿名案件", str(data))
        self.assertFalse(any("在办" in i["reason"] for i in data["items"] if i["id"] == archived))

    def test_no_false_authority_and_no_rejected_or_superseded_material(self):
        source = self.add(url="https://www.court.gov.cn/example")
        repost = self.add(title="最高人民法院典型案例评论", url="https://court.gov.cn.example.org/article")
        rejected = self.add()
        obsolete = self.add()
        with self.db() as conn:
            conn.execute("""INSERT INTO national_law_articles
                (article_id,bbbs,official_title,normalized_title,status_code,created_at,updated_at)
                VALUES (?,'test','旧规','旧规',1,?,?)""", (obsolete, self.today, self.today))
        self.feedback(rejected, "not_interested")
        data = self.load()
        self.assertEqual([i["id"] for i in data["items"]], [source, repost])
        self.assertNotIn("权威", data["items"][1]["reason"])
        self.assertEqual(self.load(exclude_ids=f"{source},{repost}")["total"], 0)

    def test_recent_feedback_and_variety(self):
        articles = [self.add() for _ in range(12)]
        other = self.add("知识产权")
        for article, action in zip(articles, ("opened", "done", "skipped")):
            self.feedback(article, action)
        data = self.load()
        self.assertIn(other, [i["id"] for i in data["categories"][0]["items"]])
        self.assertTrue(set(articles[:3]).isdisjoint(i["id"] for i in data["items"]))
