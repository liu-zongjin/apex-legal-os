"""Regression tests for the corrected Fada batch and its historical notes."""
import importlib.util
import sqlite3
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock

from backend.fada_catalog import FadaCatalog, _fada_stable_id
from backend.fada_resources import batches_from_page, embedded_answers, with_verified_fada_batches

RESOURCE_DIR = Path(__file__).resolve().parents[1] / "fada-wang"
BATCH = "法答网精选答问（第二十七批）——未成年人司法保护专题"
SOURCE = ("https://mp.weixin.qq.com/s?__biz=MzA3MjEwNzYzOQ%3D%3D"
          "&mid=2650840633&idx=1&sn=addc8407f66c4aea84b66b4c6ec27138")
Q3 = "问题3：申请执行人申请给付抚养费，是否受到申请执行时效的限制？"
OLD_Q5 = "问题5：刑事案件中未成年人心理测评报告的证据属性如何认定？"
WRONG = "匿名旧缓存：应在判决生效后两年内申请。"
OLD_QUESTIONS = [
    "问题1：男女双方未离婚，一方以子女名义主张分居期间的抚养费，应否支持？",
    "问题2：抚养费纠纷案件诉讼费的收费标准如何认定？",
    Q3,
    "问题4：人民法院应当如何开展家庭教育指导，以实现案件办理政治效果、社会效果、法律效果统一？",
    OLD_Q5,
]


def old_batches():
    return [
        {"title": "其他批次", "qa_pairs": [{"question": "匿名对照问题", "answer": "匿名对照答复。"}]},
        {"title": BATCH, "url": "https://example.test/old",
         "qa_pairs": [{"question": question, "answer": WRONG} for question in OLD_QUESTIONS]},
    ]


def load_crawler():
    spec = importlib.util.spec_from_file_location("crawl_fada", RESOURCE_DIR / "crawl_fada.py")
    crawler = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(crawler)
    return crawler


class FadaErrataTests(unittest.TestCase):
    def test_shipped_page_contains_five_sourced_answers(self):
        page = (RESOURCE_DIR / "fada_wang_search.html").read_text(encoding="utf-8")
        rows = [row for row in embedded_answers(page) if row["batch"] == BATCH]
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[2]["question"], Q3)
        self.assertIn("最佳效果", rows[3]["question"])
        self.assertIn("法定代理人", rows[4]["question"])
        self.assertIn("上诉人", rows[4]["answer"])
        self.assertEqual(rows[4]["previous_question"], OLD_Q5)
        self.assertTrue(all(row["source_label"] and row["source_revision"] for row in rows))
        self.assertTrue(all(row["source_summary"] and row["url"] == SOURCE for row in rows))
        self.assertTrue(all(row["answer"] and "补录待核" not in row["answer"] for row in rows))
        self.assertRegex(rows[2]["answer"], r"(抚养|义务).*存续.*(执行时效|申请执行期间)")

    def test_runtime_corrects_cached_answers_and_keeps_historical_notes_separate(self):
        with tempfile.TemporaryDirectory() as temp:
            catalog = FadaCatalog(RESOURCE_DIR, Path(temp))
            catalog.save_raw_batches(old_batches())
            cache_before = catalog.data_path.read_bytes()
            old_q5_id = _fada_stable_id(BATCH, OLD_Q5)
            catalog.save_notes({
                old_q5_id: "匿名第五问历史笔记",
                f"note-{BATCH}-4": "匿名位置键第五问历史笔记",
                f"note-{BATCH}-2": "匿名第三问原笔记",
            })
            notes_before = catalog.notes_path.read_bytes()

            items = catalog.load_structured_items(include_notes=True)
            rows = [row for row in items if row["batch"] == BATCH]
            self.assertEqual(len(rows), 5)
            self.assertEqual([row["id"] for row in rows[:4]],
                             [_fada_stable_id(BATCH, question) for question in OLD_QUESTIONS[:4]])
            self.assertEqual(rows[2]["note"], "匿名第三问原笔记")
            self.assertNotEqual(rows[4]["id"], old_q5_id)
            self.assertFalse(rows[4].get("note"))
            self.assertEqual(items[0]["answer"], "匿名对照答复。")
            self.assertNotIn(WRONG, " ".join(row["answer"] for row in rows))

            history = catalog.load_structured_items(include_notes=True, include_history=True)
            archived, = [row for row in history if row.get("archived")]
            self.assertEqual((archived["id"], archived["question"]), (old_q5_id, OLD_Q5))
            self.assertFalse(archived.get("answer"))
            self.assertEqual(archived["note"], "匿名第五问历史笔记")
            note, = [entry for entry in catalog.load_note_entries() if entry["fada_id"] == old_q5_id]
            self.assertEqual(note["article_title"], OLD_Q5)
            self.assertFalse(any(entry["fada_id"] == rows[4]["id"] for entry in catalog.load_note_entries()))

            self.assertEqual(catalog.load_raw_batches(), old_batches())
            self.assertEqual(catalog.data_path.read_bytes(), cache_before)
            self.assertEqual(catalog.notes_path.read_bytes(), notes_before)

    def test_q5_legacy_position_key_without_stable_note_stays_on_old_question(self):
        with tempfile.TemporaryDirectory() as temp:
            catalog = FadaCatalog(RESOURCE_DIR, Path(temp))
            catalog.save_raw_batches(old_batches())
            catalog.save_notes({f"note-{BATCH}-5": "匿名全局位置键笔记"})
            rows = catalog.load_structured_items(include_notes=True, include_history=True)
            archived, = [row for row in rows if row.get("archived")]
            self.assertEqual(archived["note"], "匿名全局位置键笔记")
            active_q5, = [row for row in rows
                          if not row.get("archived") and row["batch"] == BATCH and row["batchIndex"] == 4]
            self.assertFalse(active_q5.get("note"))

    def test_verified_full_cache_takes_precedence_over_bundled_summary(self):
        with tempfile.TemporaryDirectory() as temp:
            catalog = FadaCatalog(RESOURCE_DIR, Path(temp))
            bundled, = [batch for batch in batches_from_page(catalog.source_path.read_text(encoding="utf-8"))
                        if batch["title"] == BATCH]
            full_answer = "匿名官方全文导入测试。"
            bundled["qa_pairs"][2]["answer"] = full_answer
            catalog.save_raw_batches([{**bundled, "source_summary": False}])
            q3 = next(row for row in catalog.load_structured_items() if row["question"] == Q3)
            self.assertEqual(q3["answer"], full_answer)
            self.assertFalse(q3["source_summary"])

    def test_missing_verified_bundle_does_not_expose_stale_answers(self):
        with tempfile.TemporaryDirectory() as temp:
            missing = Path(temp) / "missing.html"
            with self.assertLogs("backend.fada_resources", level="WARNING"):
                safe = with_verified_fada_batches(old_batches(), missing)
        self.assertEqual(safe, old_batches()[:1])

    def test_restored_exports_use_current_answer_and_old_case_links_stay_separate(self):
        from docx import Document
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from backend.fada_routes import create_router

        with tempfile.TemporaryDirectory() as temp:
            catalog = FadaCatalog(RESOURCE_DIR, Path(temp))
            catalog.save_raw_batches(old_batches())
            old_q5_id = _fada_stable_id(BATCH, OLD_Q5)
            catalog.save_notes({old_q5_id: "匿名第五问历史笔记"})
            db = Path(temp) / "anonymous.db"
            with sqlite3.connect(db) as conn:
                conn.executescript("""
                    CREATE TABLE articles(id INTEGER, source_hash TEXT);
                    CREATE TABLE research_project_articles(article_id INTEGER, project_id INTEGER);
                    CREATE TABLE research_projects(id INTEGER, case_id INTEGER);
                    INSERT INTO research_project_articles VALUES (1, 1);
                    INSERT INTO research_projects VALUES (1, 42);
                """)
                conn.execute("INSERT INTO articles VALUES (1, ?)", (f"fada-wang:{old_q5_id}",))

            def get_db():
                conn = sqlite3.connect(db)
                conn.row_factory = sqlite3.Row
                return conn

            call_ai = AsyncMock(return_value=("匿名精炼结论。", None, "fixture-model"))
            app = FastAPI()
            app.include_router(create_router(catalog, get_db=get_db, compute_hash=lambda value: value,
                                             call_ai=call_ai, ensure_case_research_project=None))
            with TestClient(app) as client:
                page = client.get("/fada-wang")
                self.assertEqual(page.status_code, 200)
                rendered_rows = [row for row in embedded_answers(page.text) if row["batch"] == BATCH]
                self.assertEqual(len(rendered_rows), 5)
                self.assertNotIn(WRONG, page.text)
                self.assertNotIn("匿名第五问历史笔记", page.text)
                response = client.get("/api/fada-items", params={"batch": BATCH})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["total"], 5)
                items = response.json()["items"]
                q3 = next(item for item in items if item["question"] == Q3)
                new_q5 = next(item for item in items if item["batchIndex"] == 4)
                self.assertEqual(q3["source_label"], rendered_rows[2]["source_label"])
                self.assertEqual(q3["source_revision"], rendered_rows[2]["source_revision"])
                links = f"/api/fada-case-links/{old_q5_id}"
                self.assertEqual(client.get(links).json()["case_ids"], [42])
                self.assertEqual(client.get(f"/api/fada-case-links/{new_q5['id']}").json()["case_ids"], [])

                stale_payload = {"batch": BATCH, "question": Q3, "answer": WRONG,
                                 "url": "https://example.test/old"}
                for payload in (stale_payload, {**stale_payload, "item_id": q3["id"]}):
                    word = client.post("/api/fada-word", json=payload)
                    self.assertEqual(word.status_code, 200)
                    text = "\n".join(p.text for p in Document(BytesIO(word.content)).paragraphs)
                    self.assertIn(SOURCE, text)
                    self.assertNotIn(WRONG, text)
                self.assertEqual(client.post("/api/fada-word", json={
                    "batch": BATCH, "question": OLD_Q5, "answer": WRONG,
                }).status_code, 404)
                summary = client.post("/api/fada-summary", json={"item_id": q3["id"]})
                self.assertEqual(summary.status_code, 200)
                self.assertEqual(summary.json()["summary"], "匿名精炼结论。")
            call_ai.assert_awaited_once()

    def test_official_import_requires_provenance_and_all_five_answers(self):
        crawler = load_crawler()
        questions = OLD_QUESTIONS[:4] + ["问题5：法定代理人提出上诉时如何列明？"]
        answers = ["匿名答复。"] * 5
        answers[2] = "匿名测试段落包含抚养法律关系存续期间。"
        paragraphs = [f"<p>{question}</p><p>{answer}</p>" for question, answer in zip(questions, answers)]

        def mirror(body, label="最高人民法院微信公众号"):
            return (f'<div class="article_content"><p>来源：{label}</p>'
                    f'<div class="detail_content">{"".join(body)}</div></div>')

        batch = crawler.parse_official_fada_batch_27(mirror(paragraphs))
        self.assertEqual(batch["url"], SOURCE)
        self.assertEqual([row["answer"] for row in batch["qa_pairs"]], answers)
        self.assertEqual(batch["qa_pairs"][3]["identity_question"], OLD_QUESTIONS[3])
        self.assertEqual(batch["qa_pairs"][4]["previous_question"], OLD_Q5)
        with self.assertRaises(ValueError):
            crawler.parse_official_fada_batch_27(mirror(paragraphs[:4]))
        with self.assertRaises(ValueError):
            crawler.parse_official_fada_batch_27(mirror(paragraphs, "匿名来源"))

    def test_legacy_html_generator_replaces_the_stale_batch(self):
        crawler = load_crawler()
        generated = crawler.generate_searchable_html(old_batches()[1:])
        rows = embedded_answers(generated)
        self.assertEqual(len(rows), 5)
        self.assertNotIn(WRONG, generated)
        self.assertIn("法定代理人", rows[4]["question"])
        self.assertIn('id="searchScope"', generated)
        generated = crawler.generate_searchable_html([
            {"title": "匿名批次", "qa_pairs": [{"question": "问题", "answer": "</script>"}]},
        ])
        self.assertNotIn('"answer": "</script>"', generated)
        self.assertEqual(embedded_answers(generated)[0]["answer"], "</script>")


if __name__ == "__main__":
    unittest.main()
