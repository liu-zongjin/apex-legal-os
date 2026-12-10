import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from backend import case_research, public_case_web

JUDGMENT_WIKITEXT = """{{Header/裁判文书
|title=某建设公司、某置业公司建设工程施工合同纠纷二审民事判决书
|court=中华人民共和国最高人民法院
|type=民事判决书
|案号=（2021）最高法民终958号
|year=2021
|month=12
|day=20
|docid=deadbeef
}}
{{gap}}上诉人某建设公司因与被上诉人某置业公司建设工程施工合同纠纷一案，不服高级人民法院民事判决，向本院提起上诉。

== 本院查明 ==
{{gap}}2016年，某资产公司将其对某置业公司的全部债权转让给某投资公司，转让协议约定建设工程价款优先受偿权随主债权一并转让。

== 本院认为 ==
{{gap}}建设工程价款优先受偿权系法定优先权，其功能在于保障承包人工程价款债权的实现，随主债权转让而转让，受让人可以主张建设工程价款优先受偿权。{{PRC-redact|1}}

判决如下：
驳回上诉，维持原判。

[[Category:2021年]]
[[Category:2021年12月20日]]
[[Category:中华人民共和国民事判决书]]
[[Category:中华人民共和国最高人民法院]]
"""

DISAMBIG_WIKITEXT = """{{裁判文书消歧义页
| title = 中华人民共和国最高人民法院（2021）最高法知民终2480号民事判决书
| court = 中华人民共和国最高人民法院
| type = 民事判决书
}}
* [[美国某公司、岳阳某生物科技公司等侵害发明专利权纠纷二审判决书]]
"""

PLAN = {
    "core_issue": "建设工程价款债权转让后受让人能否主张优先受偿权",
    "essential_terms": ["建设工程价款", "债权转让", "受让人", "优先受偿权"],
    "required_term_groups": [
        ["建设工程价款", "工程价款"],
        ["债权转让", "转让"],
        ["优先受偿权", "优先权"],
    ],
    "strict_issue_match": True,
}

FIXED_QUERY = "建设工程价款债权转让后，受让人能否主张建设工程价款优先受偿权？"


class WikiSourceQueryTests(unittest.TestCase):
    def test_plan_becomes_issue_queries(self):
        queries = public_case_web.build_wikisource_queries(PLAN)
        self.assertTrue(queries)
        self.assertEqual(queries[0]["id"], "issue_groups")
        self.assertIn("建设工程价款", queries[0]["query"])
        self.assertIn("债权转让", queries[0]["query"])

    def test_case_number_query_uses_intitle(self):
        plan = dict(PLAN, core_issue="参见（2021）最高法民终958号裁判观点")
        queries = public_case_web.build_wikisource_queries(plan)
        self.assertTrue(any(query["query"].startswith("intitle:") for query in queries))


class JudgmentParseTests(unittest.TestCase):
    def test_cached_source_returns_verbatim_and_timestamp_even_when_old(self):
        import sqlite3
        connection = sqlite3.connect(':memory:')
        connection.row_factory = sqlite3.Row
        connection.execute(public_case_web._PAGE_SCHEMA)
        connection.execute('INSERT INTO public_page_cache VALUES (?, ?, ?)',
                           ('匿名判决书', '{{header}}\n保留原始文本', '2020-01-01T00:00:00+00:00'))
        # Use a non-closing wrapper because the production method owns its connection.
        class Connection:
            def execute(self, *args): return connection.execute(*args)
            def close(self): pass
        with patch.object(public_case_web, '_cache_connection', return_value=Connection()):
            record = public_case_web.cached_source_record('匿名判决书')
            self.assertEqual(record['source_text'], '{{header}}\n保留原始文本')
            self.assertEqual(record['cached_at'], '2020-01-01T00:00:00+00:00')
            self.assertEqual(record['body_text'], '保留原始文本')
            self.assertEqual(record['title'], '匿名判决书')
            self.assertEqual(record['case_number'], '')
            self.assertIsNone(public_case_web.cached_source_record('不存在'))
        connection.close()

    def test_cached_source_preserves_redactions_signatures_numbers_and_notes(self):
        wikitext = """{{Header/裁判文书
|court=某市人民法院
|type=民事判决书
|案号=（2025）示民初98号
|year=2025
|month=2
|day=10
}}
{{gap}}匿名{{PRC-redact|2}}公司、未知提交人。

== 本院认为 ==
<p>原款123,456.78元，余额&lt;100元。</p>
原记录<ref name="caption"/>保有案涉数字<ref>附记：凭证条目987.65元</ref>和[[法律全文|法条名称]]。

判决如下：
{{gap}}一、给付98元。
{{裁判文书署名|1=
审判员{{gap}}某甲
二〇二五年二月十日
书记员{{gap}}某乙
}}
{{未展开模板|说明456元}}
{{PD-PRC-exempt}}
[[Category:2025年]]
"""
        row = {'wikitext': wikitext, 'created_at': '2026-01-01T00:00:00+00:00'}
        connection = unittest.mock.Mock()
        connection.execute.return_value.fetchone.return_value = row
        with patch.object(public_case_web, '_cache_connection', return_value=connection):
            record = public_case_web.cached_source_record('匿名合同判决书')

        self.assertEqual(record['source_text'], wikitext)
        self.assertEqual(record['court'], '某市人民法院')
        self.assertEqual(record['case_number'], '（2025）示民初98号')
        self.assertEqual(record['document_type'], '民事判决书')
        self.assertEqual(record['judgment_date'], '2025-02-10')
        body = record['body_text']
        self.assertIn('匿名××公司、未知提交人。', body)
        self.assertIn('本院认为\n\n原款123,456.78元，余额<100元。', body)
        self.assertIn('原记录〔注〕保有案涉数字〔注：附记：凭证条目987.65元〕和法条名称。', body)
        self.assertIn('判决如下：\n\u3000\u3000一、给付98元。', body)
        self.assertIn('审判员\u3000\u3000某甲\n二〇二五年二月十日\n书记员\u3000\u3000某乙', body)
        self.assertIn('{{未展开模板|说明456元}}', body)
        for markup in ('Header/裁判文书', '裁判文书署名', 'PD-PRC-exempt', 'Category:', '<p>'):
            self.assertNotIn(markup, body)
        connection.close.assert_called_once()

    def test_cached_source_route_returns_record_or_404(self):
        from fastapi import HTTPException
        from backend import main
        expected = {'source_text': '原始来源文本', 'cached_at': '2026-01-01T00:00:00+00:00'}
        with patch.object(public_case_web, 'cached_source_record', return_value=expected):
            self.assertEqual(main.public_case_cached_source('匿名判决书'), expected)
        with patch.object(public_case_web, 'cached_source_record', return_value=None):
            with self.assertRaises(HTTPException) as error:
                main.public_case_cached_source('不存在')
            self.assertEqual(error.exception.status_code, 404)

    def test_header_fields_and_excerpt(self):
        case = public_case_web.parse_judgment_page(
            "某建设公司、某置业公司建设工程施工合同纠纷二审民事判决书",
            JUDGMENT_WIKITEXT,
            required_terms=["债权转让", "优先受偿权"],
        )
        self.assertEqual(case["case_number"], "（2021）最高法民终958号")
        self.assertEqual(case["court"], "中华人民共和国最高人民法院")
        self.assertEqual(case["judgment_date"], "2021-12-20")
        self.assertEqual(case["source_kind"], "wikisource")
        self.assertEqual(case["authority_type"], "最高人民法院案例")
        self.assertIn("债权转让", case["matched_excerpt"])
        self.assertIn("优先受偿权", case["holding"])
        self.assertNotIn("{{", case["holding"])
        self.assertTrue(case["source_url"].startswith("https://zh.wikisource.org/wiki/"))

    def test_incomplete_header_does_not_fill_missing_month_or_day(self):
        month_only = JUDGMENT_WIKITEXT.replace("|day=20\n", "").replace("[[Category:2021年12月20日]]", "")
        year_only = month_only.replace("|month=12\n", "")
        for text, precision in ((month_only, "month"), (year_only, "year")):
            with self.subTest(precision=precision):
                case = public_case_web.parse_judgment_page("匿名判决书", text)
                self.assertEqual(case["judgment_date"], "")
                self.assertEqual(case["year"], "2021")
                self.assertEqual(case["judgment_date_precision"], precision)

    def test_complete_matching_date_category_can_supply_missing_day(self):
        case = public_case_web.parse_judgment_page(
            "匿名判决书", JUDGMENT_WIKITEXT.replace("|day=20\n", ""),
        )
        self.assertEqual(case["judgment_date"], "2021-12-20")
        self.assertEqual(case["judgment_date_precision"], "day")

    def test_disambiguation_page_is_detected(self):
        self.assertTrue(public_case_web.is_disambiguation(DISAMBIG_WIKITEXT, "（2021）最高法民终958号民事判决书"))
        self.assertFalse(public_case_web.is_disambiguation(JUDGMENT_WIKITEXT, "某建设工程施工合同纠纷案"))

    def test_link_targets_keep_judgment_links_only(self):
        targets = public_case_web._link_targets(DISAMBIG_WIKITEXT)
        self.assertEqual(targets, ["美国某公司、岳阳某生物科技公司等侵害发明专利权纠纷二审判决书"])


class PublicCaseSearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_archive_reads_first_hits_from_distinct_queries_together(self):
        events = []

        async def search(session, query, limit, **kwargs):
            events.append(('search', query))
            return [{'title':query+'甲判决书'}, {'title':query+'乙判决书'}]

        async def bodies(session, titles, **kwargs):
            events.append(('read', titles))
            return {}

        plan = {'research_paths':[{'id':'p0','queries':['甲查询','乙查询']}]}
        with patch.object(public_case_web,'_cache_load',return_value=None), patch.object(public_case_web,'_titles_load',return_value=[]), patch.object(public_case_web,'_titles_store'), patch.object(public_case_web,'_search_titles',side_effect=search), patch.object(public_case_web,'_fetch_pages',side_effect=bodies):
            await public_case_web._search_wikisource_cases(plan)
        self.assertEqual(events[:2], [('search','甲查询'),('search','乙查询')])
        self.assertEqual(events[2][1][:2], ['甲查询甲判决书','乙查询甲判决书'])

    async def test_public_only_search_never_touches_mcp(self):
        fake_case = public_case_web.parse_judgment_page(
            "某建设公司、某置业公司建设工程施工合同纠纷二审民事判决书",
            JUDGMENT_WIKITEXT,
            required_terms=["债权转让", "优先受偿权"],
        )
        public_result = {
            "cases": [fake_case],
            "retrieval_runs": [{"source": "wikisource", "query_id": "neutral", "query": "x", "result_count": 1}],
            "errors": [],
        }
        mcp = AsyncMock()
        with patch("backend.public_case_web.search_public_cases", AsyncMock(return_value=public_result)), patch.object(
            case_research, "search_authoritative_cases", mcp
        ):
            result = await case_research.search_cases_structured(
                FIXED_QUERY, top_k=5, sources=("wikisource",)
            )
        mcp.assert_not_awaited()
        self.assertEqual(len(result["cases"]), 1)
        self.assertEqual(result["coverage"]["sources_used"], ["wikisource"])
        self.assertEqual(result["cases"][0]["verification"]["status"], "archived")
        self.assertEqual(result["cases"][0]["verification"]["authority_status"], "public_archive")
        self.assertIn("网络公开裁判文书案例数据库（公开存档）", result["result"])
        self.assertNotIn("维基文库", result["result"])

    async def test_public_failure_returns_empty_instead_of_502(self):
        with patch(
            "backend.public_case_web.search_public_cases",
            AsyncMock(side_effect=public_case_web.PublicCaseError("维基文库暂不可达：ConnectTimeout")),
        ):
            result = await case_research.search_cases_structured(
                FIXED_QUERY, top_k=5, sources=("wikisource",)
            )
        self.assertEqual(result["cases"], [])
        self.assertTrue(result["errors"])
        self.assertIn("部分检索或正文读取未完成", result["result"])
        self.assertIn("不代表相关案例不存在", result["result"])


if __name__ == "__main__":
    unittest.main()


class AutoMcpGateTests(unittest.TestCase):
    """公开互联网案例模式、仅本地模式都不得自动补检 MCP。"""

    def test_public_web_and_local_only_block_auto_mcp(self):
        import asyncio

        # 前面的用例可能已关闭事件循环；backend.main 在导入时创建 asyncio.Lock。
        try:
            asyncio.get_event_loop()
        except RuntimeError:
            asyncio.set_event_loop(asyncio.new_event_loop())
        from backend.main import _auto_mcp_allowed

        self.assertFalse(_auto_mcp_allowed("public_web_cases", False))
        self.assertFalse(_auto_mcp_allowed("public_web_cases", True))
        self.assertFalse(_auto_mcp_allowed("local_only", False))
        self.assertTrue(_auto_mcp_allowed("hybrid", False))
        self.assertFalse(_auto_mcp_allowed("hybrid", True))
        # 用户已显式勾选 MCP 时同样关闭自动补检，避免夹带未勾选来源。
        self.assertFalse(_auto_mcp_allowed("mcp:aluris", True))


class PublicCaseResilienceTests(unittest.IsolatedAsyncioTestCase):
    """限流、缓存与检索式去重：这三处决定了公开检索在真实网络下的可用性。"""

    def test_identical_bag_of_words_is_sent_once(self):
        plan = dict(PLAN, essential_terms=["建设工程价款", "优先受偿权", "债权转让"], required_term_groups=[
            ["建设工程价款"], ["优先受偿权"], ["债权转让"],
        ])
        queries = public_case_web.build_wikisource_queries(plan)
        bags = {tuple(sorted(query["query"].split())) for query in queries}
        self.assertEqual(len(bags), len(queries))

    async def test_fresh_cache_skips_network(self):
        plan = dict(PLAN)
        case = public_case_web.parse_judgment_page(
            "某建设公司建设工程施工合同纠纷民事判决书", JUDGMENT_WIKITEXT, required_terms=["债权转让"]
        )
        import tempfile
        from pathlib import Path
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        cache_patch = patch.object(public_case_web, "_cache_path", return_value=Path(folder.name) / "cache.db")
        cache_patch.start()
        self.addCleanup(cache_patch.stop)
        key = public_case_web._cache_key(plan, 2)
        public_case_web._cache_store(key, plan, [case], [{"source": "wikisource", "result_count": 1}])
        network = AsyncMock()
        with patch.object(public_case_web, "_search_titles", network), patch.object(
            public_case_web, "_fetch_pages", network
        ):
            result = await public_case_web._search_wikisource_cases(plan, limit=2)
        network.assert_not_awaited()
        self.assertEqual(len(result["cases"]), 1)
        self.assertEqual(result["retrieval_runs"][0]["cache"], "fresh")

    async def test_legacy_cache_preserves_hits_without_treating_imputed_first_day_as_exact(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder, patch.object(
            public_case_web, "_cache_path", return_value=Path(folder) / "cache.db",
        ):
            old_bodies = []
            for title, number in (
                ("有原始日字段的文书", "958号"), ("只有年月字段的文书", "959号"), ("没有原始页面的文书", "960号")
            ):
                body = public_case_web.parse_judgment_page(title, JUDGMENT_WIKITEXT.replace("958号", number))
                body["judgment_date"] = "2021-12-01"
                body.pop("judgment_date_precision")
                old_bodies.append(body)
            public_case_web._cache_store(public_case_web._cache_key(PLAN, 6), PLAN, old_bodies, [])
            public_case_web._page_cache_store({
                "有原始日字段的文书": JUDGMENT_WIKITEXT.replace("|day=20", "|day=1").replace("12月20日", "12月1日"),
                "只有年月字段的文书": JUDGMENT_WIKITEXT.replace("958号", "959号").replace("|day=20\n", "").replace("[[Category:2021年12月20日]]", ""),
            })
            network = AsyncMock()
            with patch.object(public_case_web, "_search_titles", network), patch.object(public_case_web, "_fetch_pages", network):
                result = await public_case_web._search_wikisource_cases(PLAN)
            network.assert_not_awaited()
        self.assertEqual([case["judgment_date"] for case in result["cases"]], ["2021-12-01", "", ""])
        self.assertEqual([case["judgment_date_precision"] for case in result["cases"]], ["day", "month", "year"])

    async def test_fresh_snippet_keeps_same_docket_cached_body_after_rate_limit(self):
        title = "某建设工程合同纠纷（2021）最高法民终958号判决书"
        body = public_case_web.parse_judgment_page(title, JUDGMENT_WIKITEXT)
        cache_time = datetime(2026, 11, 2, 12, tzinfo=timezone.utc)
        old_run = {"source": "wikisource", "result_count": 1}
        cache = ([body], [old_run], public_case_web._CACHE_TTL_SECONDS + 1, cache_time)
        titles = [{"title": title}, {"title": "另一则判决书"}]
        fetch = AsyncMock(side_effect=public_case_web.PublicCaseError("HTTP 429"))
        with patch.object(public_case_web, "_cache_load", return_value=cache), patch.object(
            public_case_web, "_titles_load", return_value=titles,
        ), patch.object(public_case_web, "_fetch_pages", fetch), patch.object(
            public_case_web, "_cache_store",
        ) as store:
            result = await public_case_web._search_wikisource_cases(PLAN, limit=2)

        fetch.assert_awaited_once()
        store.assert_not_called()
        self.assertEqual([case["title"] for case in result["cases"]], ["另一则判决书", title])
        self.assertEqual(result["cases"][-1]["cached_at"], "2026-11-02T12:00:00+00:00")
        self.assertTrue(result["cases"][-1]["body_fetched"])
        self.assertIn("HTTP 429", [error["message"] for error in result["errors"]])
        self.assertIn("补用 1 件既有缓存正文", result["errors"][0]["message"])
        self.assertEqual(case_research._archive_verification(result["cases"][-1])["link_status"], "stale_cache")
        self.assertEqual(result["retrieval_runs"][-1]["cache"], "stale")
        self.assertNotIn("cache_status", body)
        self.assertNotIn("cache", old_run)

    async def test_cache_recovery_does_not_replace_a_new_body_or_refresh_its_age(self):
        old_title = "甲合同纠纷（2021）最高法民终958号判决书"
        second_title = "乙合同纠纷（2021）最高法民终959号判决书"
        old = public_case_web.parse_judgment_page(old_title, JUDGMENT_WIKITEXT)
        second = public_case_web.parse_judgment_page(second_title, JUDGMENT_WIKITEXT.replace("958号", "959号"))
        cache_time = datetime(2026, 11, 2, 12, tzinfo=timezone.utc)
        titles = [{"title": old_title}, {"title": second_title}]
        fresh_body = JUDGMENT_WIKITEXT.replace("维持原判", "改判")
        for age, expect_second in (
            (public_case_web._CACHE_TTL_SECONDS + 1, True),
            (public_case_web._CACHE_STALE_SECONDS + 1, False),
        ):
            with self.subTest(age=age), patch.object(
                public_case_web, "_cache_load", return_value=([old, second], [], age, cache_time),
            ), patch.object(public_case_web, "_titles_load", return_value=titles), patch.object(
                public_case_web, "_fetch_pages", AsyncMock(return_value={old_title: fresh_body}),
            ), patch.object(public_case_web, "_cache_store") as store:
                result = await public_case_web._search_wikisource_cases(PLAN, limit=2)

            bodies = [case for case in result["cases"] if case.get("body_fetched")]
            self.assertEqual([case["title"] for case in bodies], [old_title, second_title] if expect_second else [old_title])
            self.assertIn("改判", bodies[0]["disposition"])
            self.assertNotIn("cached_at", bodies[0])
            if expect_second:
                store.assert_not_called()
                self.assertEqual(bodies[-1]["cache_status"], "stale")
            else:
                store.assert_called_once()

    async def test_busy_search_falls_back_to_rest(self):
        session = AsyncMock()
        rest_hits = [{"title": "某判决书", "snippet": "x", "wordcount": 0}]
        with patch.object(public_case_web, "_api_search", AsyncMock(
            side_effect=public_case_web.PublicCaseError("维基文库检索排队（Search is currently too busy）")
        )), patch.object(public_case_web, "_html_search", AsyncMock(side_effect=public_case_web.PublicCaseError("网页不可达"))), patch.object(public_case_web, "_rest_search", AsyncMock(return_value=rest_hits)) as rest:
            hits = await public_case_web._search_titles(session, "建设工程价款", 2)
        rest.assert_awaited_once()
        self.assertEqual(hits, rest_hits)
