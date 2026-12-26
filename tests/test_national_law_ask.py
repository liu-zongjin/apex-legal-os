"""National law questions through the actual form endpoint with offline fixtures."""

import json
import unittest
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import ai_context, main, national_law_documents, national_law_mcp, national_law_qa
from backend.ai_strategy import DEFAULT_STRATEGY
from backend.legal_provisions import _int_to_chinese_number


class NationalLawAskTests(unittest.TestCase):
    modes = (
        {"source_mode": "mcp:national_law"},
        {"source_mode": "mcp:national_law", "national_lookup_only": "true"},
        {"source_mode": "national_law_only"},
    )

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        tmp = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch.object(main, "DB_PATH", tmp / "anonymous.db"))
        main.init_db()
        strategy = {"id": 1, "version_label": "匿名", "config": deepcopy(DEFAULT_STRATEGY)}
        stack.enter_context(patch.object(main, "ai_strategy_snapshot", return_value=strategy))
        stack.enter_context(patch.object(ai_context, "CALL_AI", None))
        self.models = [
            stack.enter_context(patch.object(main, name, new=AsyncMock(side_effect=AssertionError(name))))
            for name in ("_call_ai_with_fallback", "_call_ai_answer_with_continuation", "_resolve_follow_up_question", "_plan_ask_intent")
        ]
        stack.enter_context(patch.object(main, "_get_kb_meta", side_effect=AssertionError("local search")))
        stack.enter_context(patch.object(national_law_mcp, "_request_json", side_effect=self.official_api))
        self.load = stack.enter_context(patch.object(national_law_documents, "load_official_law_document",
                                                    side_effect=self.official_document))
        app = FastAPI()
        app.post("/api/ask")(main.ask_question)
        self.client = stack.enter_context(TestClient(app))

    async def official_api(self, method, path, *, json_body=None, params=None):
        if (method, path) == ("POST", "/law-search/search/list"):
            self.assertEqual(json_body["searchRange"], 1)
            self.assertIn(json_body["searchContent"], (self.short_title, self.law["title"]))
            interpretation = dict(self.law, bbbs="other", score=100,
                                  title=f"最高人民法院关于适用《{self.law['title']}》的解释")
            return {"total": 2, "rows": [interpretation, self.law]}
        if (method, path) == ("GET", "/law-search/search/flfgDetails"):
            self.assertEqual(params["bbbs"], self.law["bbbs"])
            articles = [{"title": f"第{_int_to_chinese_number(n)}条", "children": []}
                        for n in range(1, 307)]
            return {"data": dict(self.law, content={"title": self.law["title"], "children": articles})}
        self.fail(f"Unexpected lookup: {method} {path}")

    async def official_document(self, bbbs, official_detail=None, **kwargs):
        self.assertEqual(bbbs, self.law["bbbs"])
        detail = official_detail or await national_law_mcp.get_national_law_detail(bbbs)
        return detail, "<p>第一百一十条　甲。</p><p>乙。</p><p>第一百一十一条　丙。</p>", ""

    def ask(self, mode, question, title):
        self.short_title = title
        self.law = {"bbbs": "selected", "title": "中华人民共和国" + title, "sxx": 3,
                    "flxz": "法律", "gbrq": "2022-01-01", "sxrq": "2022-06-01"}
        response = self.client.post("/api/ask", data={
            **mode, "question": question, "memory_enabled": "false",
            "conversation_context": json.dumps([{"role": "user", "content": "此前问的是刑事诉讼法。"}]),
        })
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        for model in self.models:
            model.assert_not_awaited()
        self.assertEqual(result["source_mode"], mode["source_mode"])
        self.assertTrue(result["national_law_used"])
        self.assertFalse(result.get("model_used"))
        self.assertEqual(len(result["external_sources"]), 1)
        source = result["external_sources"][0]
        self.assertEqual(source["title"], self.law["title"])
        self.assertIn("id=selected", source["url"])
        return result["answer"]

    def test_article_count_from_directory_with_short_or_full_title(self):
        for mode in self.modes:
            for question in ("民诉法有多少条", "民事诉讼法有多少条"):
                with self.subTest(mode=mode, question=question):
                    answer = self.ask(mode, question, "民事诉讼法")
                    self.assertRegex(answer, r"306\s*条")
                    self.load.assert_not_awaited()

    def test_bare_article_number_returns_all_paragraphs_but_not_the_next_article(self):
        for mode in self.modes:
            with self.subTest(mode=mode):
                answer = self.ask(mode, "民法典第110条", "民法典")
                self.assertIn("甲。", answer)
                self.assertIn("乙。", answer)
                self.assertNotIn("丙。", answer)

    def test_without_model_never_enters_other_modes_or_analytical_tasks(self):
        for mode, question in [
            ("mcp:national_law", "民法典第110条怎么理解"),
            ("direct_ai", "民诉法有多少条"),
            ("mcp:national_law,aluris", "民法典第110条"),
        ]:
            result = self.client.post("/api/ask", data={
                "question": question, "source_mode": mode, "national_lookup_only": "true",
                "memory_enabled": "false",
            })
            self.assertEqual(result.status_code, 400)
        for model in self.models:
            model.assert_not_awaited()

    def test_do_not_substitute_another_title_or_guess_from_partial_numbering(self):
        for query in ("这部法有几条", "请解释民法典第110条", "民法典第110条与第120条有何区别", "民诉法和刑诉法有多少条"):
            self.assertIsNone(national_law_qa.parse_lookup(query))
        self.assertEqual(national_law_qa.parse_lookup("现行《中华人民共和国民法典》第一百一十条原文").numbers, (110,))
        self.assertEqual(national_law_qa._count(["第一条", "第三条"]), 0)
        self.assertEqual(national_law_qa._count(["第一条", "第一条"]), 0)
        self.assertEqual(national_law_qa._count(["第一条", "第一条之一", "第二条"]), 3)

    def test_health_check_rejects_empty_article_result(self):
        self.short_title = "民法典"
        self.law = {"title": "中华人民共和国民法典", "bbbs": "selected", "sxx": 3}
        with patch.object(national_law_mcp, "get_national_law_hits", AsyncMock(return_value=[])):
            import asyncio
            with self.assertRaises(national_law_mcp.NationalLawError):
                asyncio.run(national_law_mcp.probe_national_law_search())
