"""Synthetic task inputs only. No runtime DB, model, renderer process or saved output."""
import io
import json
import sqlite3
from unittest import TestCase
from unittest.mock import Mock, patch

from docx import Document
from fastapi import HTTPException

from backend.article_text import html_to_processing_text
from backend.ask_export_rendering import WORD_LAYOUTS, render_docx
from backend.task_legal_tools import preview_draft, search_laws, verify_article


class LocalArticleChecks(TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE articles(id INTEGER PRIMARY KEY,title TEXT,content TEXT,summary TEXT);
            INSERT INTO articles VALUES
                (1,'（2024）粤01民终999号评析',
                 '<p>案号 (2024) 粤01民终123号</p><p>收货数量与合同不符，货款为15000元。</p><script>隐含内容不得命中</script>',
                 '未交付货物'),
                (2,'第二篇','（2024）粤01民终999号 收货数量与合同不符。',''),
                (3,'法规示例','第一条 示例当事人应提交清单。第二条 示例当事人应提交清单。',''),
                (4,'空文章','','');
        """)

    def check(self, quote, number="", article=1):
        return verify_article(lambda: self.db, html_to_processing_text, article, quote, number)

    def test_article_only_no_title_summary_other_article_or_hidden_html(self):
        result = self.check("收货数量与合同不符", "（2024）粤01民终123号")
        self.assertTrue(result["matched"])
        self.assertTrue(result["case_number_matched"])
        self.assertIn("货款为15000元", result["context"])
        self.assertNotIn("隐含", result["context"])
        self.assertIn("评析", result["title"])
        self.assertIsNone(result["law"])
        self.assertIn("不能证明裁判观点", result["note"])
        wrong = self.check("收货数量与合同不符", "（2024）粤01民终999号")
        self.assertTrue(wrong["quote_matched"])
        self.assertFalse(wrong["case_number_matched"])
        self.assertFalse(wrong["matched"])
        for quote in ("隐含内容不得命中", "未交付货物", "收货数量货款为", "5000元", "货款为1500",
                      "货款为15,000元", "不符,货款", "收货 数量"):
            with self.subTest(quote=quote):
                self.assertFalse(self.check(quote)["matched"])

    def test_verbatim_quote_limit_excludes_layout_only_candidates(self):
        for other, exact in (("示 例条款", "示例条款"), ("合同金额1,200元", "合同金额1200元")):
            with self.subTest(other=other):
                prefix = (other + "。") * 10
                self.db.execute("UPDATE articles SET content=? WHERE id=3", (prefix + (exact + "。") * 2,))
                result = self.check(exact, article=3)
                self.assertTrue(result["matched"])
                self.assertTrue(result["multiple_matches"])
                self.assertEqual(result["offset"], len(prefix))
                self.assertEqual(result["quote"], exact)

    def test_layout_only_candidate_does_not_skip_overlapping_exact_quote(self):
        self.db.execute("UPDATE articles SET content='甲 乙甲乙甲乙' WHERE id=3")
        result = self.check("甲乙甲乙", article=3)
        self.assertTrue(result["matched"])
        self.assertEqual(result["offset"], 3)
        self.assertFalse(result["multiple_matches"])

    def test_local_law_metadata_dates_and_multiple_occurrences_do_not_certify_validity(self):
        self.db.executescript("""
            CREATE TABLE national_law_articles(article_id INTEGER PRIMARY KEY,status_code INTEGER,
                status_label TEXT,published_at TEXT,effective_at TEXT,last_checked_at TEXT,issuer TEXT);
            INSERT INTO national_law_articles VALUES
                (3,1,'本地记录示例','2020-01-01','2020-02-02','2024-01-03T12:34:56','其他字段');
        """)
        result = self.check("示例当事人应提交清单", article=3)
        self.assertTrue(result["matched"])
        self.assertTrue(result["multiple_matches"])
        self.assertIn("现行效力及适用版本待核", result["note"])
        self.assertEqual(result["law"], dict(status_code=1, status_label="本地记录示例",
                                             published_at="2020-01-01", effective_at="2020-02-02",
                                             last_checked_at="2024-01-03T12:34:56"))
        self.assertIsNone(self.check("收货数量与合同不符")["law"])

    def test_law_search_only_returns_bound_metadata_in_stable_pages(self):
        self.db.execute("""CREATE TABLE national_law_articles(article_id INTEGER PRIMARY KEY,
                        official_title TEXT,issuer TEXT,status_label TEXT,effective_at TEXT,last_checked_at TEXT,
                        official_content_hash TEXT)""")
        self.db.executemany("INSERT INTO national_law_articles VALUES (?,?,?,?,?,?,?)",
                            [(n, "规范示例" + str(n), "示范机关", "历史记录", "2023-01-02", "2024-01-01", "非展示字段")
                             for n in range(1, 10)])
        first = search_laws(lambda: self.db, "《规范示例》")
        self.assertEqual(first["snapshot"], "local")
        self.assertIn("适用版本", first["note"])
        self.assertEqual(first["next_page"], 2)
        self.assertEqual(len(first["items"]), 8)
        self.assertEqual(first["items"][0]["title"], "规范示例1")
        self.assertEqual(first["items"][0]["status_label"], "历史记录")
        self.assertEqual(first["items"][0]["last_checked_at"], "2024-01-01")
        self.assertNotIn("非展示字段", str(first))
        last = search_laws(lambda: self.db, "示范机关", page=2)
        self.assertIsNone(last["next_page"])
        self.assertEqual([item["article_id"] for item in last["items"]], [9])
        for token in ("货款", "评析", "历史记录", "%", "_", "' OR 1=1"):
            self.assertEqual(search_laws(lambda: self.db, token)["items"], [])

    def test_law_search_missing_table_and_invalid_input(self):
        result = search_laws(lambda: self.db, "规范")
        self.assertEqual(result["items"], [])
        self.assertIsNone(result["next_page"])
        self.assertIn("暂无", result["note"])
        for term, page in ((" ", 1), ("文" * 161, 1), ("规范", True), ("规范", -1), ("规范", 2**70)):
            with self.assertRaises(HTTPException):
                search_laws(lambda: self.db, term, page)

    def test_missing_or_oversized_source_and_incomplete_arguments_stay_pending(self):
        self.db.execute("INSERT INTO articles VALUES (5,'长文',?,'')", ("待核" * 250001,))
        self.db.execute("INSERT INTO articles VALUES (6,'大文件',zeroblob(4194305),'')")
        for article, quote, number in ((4, "空正文示例", ""), (5, "待核待核", ""), (6, "待核待核", ""),
                                       (99, "不存在的文章", ""), (1, "收货数量", "123号"), (1, "收货数量", " "),
                                       (1, "收货数量", "号" * 101), (1, "收货", ""), (1, "字" * 1201, "")):
            with self.subTest(article=article, number=number[:12]):
                response = self.check(quote, number, article)
                self.assertFalse(response["matched"])
                self.assertNotIn("context", response)
        for article in (True, 0, -1, "1", 2**63):
            with self.assertRaises(HTTPException):
                self.check("收货数量", article=article)


class StructuralDraftPreview(TestCase):
    def test_actual_word_renderer_respects_preset_and_does_not_open_or_save_a_file(self):
        def render(data, layout):
            self.assertEqual(layout, "legal_standard")
            self.assertTrue(data["answer_only"])
            return render_docx(data, layout, resolve_layout=WORD_LAYOUTS.__getitem__)

        task = dict(agent="kimi", layout="legal_standard", state="reading", study={"format": "知识包"},
                    request="请排版", workflow="timeline", result="已有内容")
        text = "# 匿名文书\n\n【待填写】\n\n|证据|摘要|\n|---|---|\n|一|匿名材料|"
        with patch("subprocess.run") as run, patch("backend.task_document_preview._render") as visual:
            result = preview_draft(task, render, text)
            run.assert_not_called()
            visual.assert_not_called()
        self.assertEqual(result["preview"], "structure")
        self.assertEqual(result["layout"]["tables"], 1)
        self.assertTrue(result["warnings"])
        self.assertNotIn("pages", result)
        self.assertNotIn("匿名", str(result))
        self.assertEqual(task["state"], "reading")
        self.assertEqual(task["result"], "已有内容")

    def test_headers_properties_identity_paths_and_body_are_never_returned(self):
        draft = Document()
        draft.sections[0].header.paragraphs[0].text = "私密页眉"
        draft.core_properties.author = "私密身份"
        draft.add_paragraph("私密正文")
        draft.add_page_break()
        draft.add_paragraph("私密文件路径")
        stream = io.BytesIO()
        draft.save(stream)
        result = preview_draft(dict(layout="custom_private"), Mock(return_value=stream.getvalue()), "私密正文")
        self.assertEqual(result["layout"]["page_breaks"], 1)
        self.assertEqual(set(result), {"preview", "layout", "note", "warnings"})
        self.assertNotIn("私密", json.dumps(result, ensure_ascii=False))
        self.assertNotIn("private", str(result))
        self.assertTrue(result["warnings"])

    def test_invalid_input_short_circuits_and_renderer_errors_are_redacted(self):
        render = Mock()
        for body, page in (("", 1), ("正文\x00", 1), ("字" * 16001, 1), ("正文", True), ("正文", 2)):
            with self.assertRaises(HTTPException):
                preview_draft({}, render, body, page)
        render.assert_not_called()
        for renderer in (Mock(return_value=b"bad package"), Mock(side_effect=OSError("private")),
                         Mock(side_effect=HTTPException(422, "private"))):
            with self.assertRaises(HTTPException) as exc:
                preview_draft({}, renderer, "正文")
            self.assertEqual(exc.exception.status_code, 422)
            self.assertNotIn("private", exc.exception.detail)
