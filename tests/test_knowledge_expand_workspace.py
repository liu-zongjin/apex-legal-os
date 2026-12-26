import asyncio
import datetime
import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
from fastapi import BackgroundTasks, HTTPException

from backend import explore_workspace_routes, finchina_mcp, main
from backend.explore_article import _EXPLORE_PUBLICATION_TZ
from backend.radar_routes import RadarReadScope


# Use the actual registered handlers so these async tests can control task scheduling.
endpoints = {route.name: route.endpoint for route in main.app.routes
             if route.path.startswith("/api/knowledge-expand/")}


class JsonRequest:
    def __init__(self, payload):
        self.payload = payload

    async def json(self):
        return self.payload


class ExploreWorkspaceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        temporary = contexts.enter_context(tempfile.TemporaryDirectory())
        contexts.enter_context(patch.object(main, "DB_PATH", Path(temporary) / "anonymous.db"))
        main.init_db()
        with main.get_db() as conn:
            explore_workspace_routes.init_workspace_tables(conn)

    async def test_domain_keyword_exclusions_and_cleanup(self):
        domain = "建设工程"
        keyword = "施工合同"
        await endpoints["delete_domain_keyword"](JsonRequest({"domain": domain, "keyword": keyword, "exclude_default": True}))
        entries = (await endpoints["get_domain_keywords"]())["keywords"]
        self.assertEqual(entries[domain], [{"keyword": keyword, "source": "excluded"}])
        await endpoints["save_domain_keywords"](JsonRequest({"keywords": {domain: [keyword]}, "source": "ai"}))
        entries = (await endpoints["get_domain_keywords"]())["keywords"]
        self.assertEqual(entries[domain], [{"keyword": keyword, "source": "ai"}])
        with self.assertRaises(HTTPException) as malformed:
            await endpoints["save_domain_keywords"](JsonRequest({"keywords": {domain: "错误示例"}}))
        self.assertEqual(malformed.exception.status_code, 400)

        custom = "匿名领域"
        row = await endpoints["add_custom_domain"](JsonRequest({"name": custom}))
        await endpoints["save_domain_keywords"](JsonRequest({"keywords": {custom: ["匿名关键词"]}}))
        await endpoints["delete_custom_domain"](row["id"])
        self.assertNotIn(custom, (await endpoints["get_domain_keywords"]())["keywords"])

    async def test_expand_sources_reject_ambiguous_effective_names(self):
        default = (await endpoints["get_sources"]())["sources"][0]
        alternative = {"name": "匿名来源", "url": "https://example.test/publication"}
        custom = await endpoints["add_source"](JsonRequest(alternative))
        with self.assertRaises(HTTPException) as ambiguous:
            await endpoints["update_source"](default["id"], JsonRequest(alternative))
        self.assertEqual(ambiguous.exception.status_code, 409)
        await endpoints["update_source"](default["id"], JsonRequest({**alternative, "name": "匿名官方发布"}))
        await endpoints["update_source"](custom["id"], JsonRequest({**alternative, "name": default["name"]}))
        with self.assertRaises(HTTPException) as reset:
            await endpoints["reset_source"](default["id"])
        self.assertEqual(reset.exception.status_code, 409)
        sources = {source["id"]: source for source in (await endpoints["get_sources"]())["sources"]}
        self.assertEqual(sources[default["id"]]["name"], "匿名官方发布")

    async def test_explore_single_and_batch_link_existing_text_and_reject_thin_copy(self):
        body = "\n\n".join(f"第{index}段讨论匿名合同纠纷，分析书面证据、实际履行与合同解释的关系。" for index in range(24))
        article_id = main.save_article("匿名文章", main.normalize_content(body), "", [], "url",
                                       source_url="https://example.test/first")
        request = JsonRequest({"url": "https://example.test/reprint", "title": "示例转载", "content": body,
                               "explore_result": True})
        request.headers = {"content-type": "application/json"}
        single = await main._submit_url(request, BackgroundTasks())
        self.assertTrue(single["duplicate"])
        self.assertEqual(single["id"], article_id)
        batch_item = {"url": "https://example.test/reprint-two", "title": "另一份转载", "body_text": body,
                      "verification_level": "content_verified", "article_id": 999999}
        new_body = body.replace("合同纠纷", "租赁纠纷")
        tasks = BackgroundTasks()
        batch = await endpoints["knowledge_expand_import_batch"](JsonRequest({"items": [
            batch_item, {**batch_item, "url": "https://example.test/new", "body_text": new_body},
        ]}), tasks)
        self.assertEqual([item["status"] for item in batch["results"]], ["duplicate", "imported"])
        self.assertEqual(batch["results"][0]["article_id"], article_id)
        self.assertEqual(len(tasks.tasks), 1)

        request = JsonRequest({"url": "https://example.test/index", "title": "示例资料",
                               "content": "<p>" + "<span></span>" * 60 + "正文</p>", "explore_result": True})
        request.headers = {"content-type": "application/json"}
        with self.assertRaises(HTTPException) as thin:
            await main._submit_url(request, BackgroundTasks())
        self.assertEqual(thin.exception.status_code, 400)

    async def test_topic_search_filters_title_and_body_and_restores_history(self):
        today = datetime.datetime.now(_EXPLORE_PUBLICATION_TZ).date().isoformat()
        base = "https://example.test"
        pages = {
            "/index.html": "".join(
                f'<li><a href="/cases/{number}.html">{title}</a> {today}</li>'
                for number, title in [
                    (10001, "建设工程裁判要旨"), (10002, "某地法院发布典型案例"), (10003, "破产程序的案例"),
                ]
            ),
        }
        cases = [
            (10001, "建设工程裁判要旨", "本案涉及实际施工人能否行使工程价款优先权。"),
            (10002, "某地法院发布典型案例", "本案研究股东出资责任及债权人保护机制。"),
            (10003, "破产程序的案例", "建设工程合同当事人申请债权确认，并提出破产债权申报。"),
        ]
        for number, title, facts in cases:
            paragraphs = "".join(f"<p>这份案例的裁判要旨引用法律规定。第{i}项分析。{facts}</p>" for i in range(18))
            pages[f"/cases/{number}.html"] = (
                f'<meta property="article:published_time" content="{today}"><article><h1>{title}</h1>{paragraphs}</article>'
            )

        def respond(request):
            if request.url.host != "example.test":
                raise AssertionError(f"Unexpected request to {request.url}")
            html = pages.get(request.url.path)
            return httpx.Response(200, text=html) if html is not None else httpx.Response(503)

        with main.get_db() as conn:
            conn.executemany("INSERT INTO expand_source_overrides(source_id,name,url) VALUES(?,?,?)", [
                ("spp_dxal", "示例权威来源", f"{base}/index.html"), ("court_jieshi", "无法访问的来源", f"{base}/offline.html"),
            ])
            article_id = conn.execute(
                "INSERT INTO articles(title,content,source_type,source_url,created_at) VALUES(?,?,?,?,?)",
                ("已入库的示例", "匿名正文", "url", f"{base}/cases/10001.html", today),
            ).lastrowid
            conn.commit()

        payload = {
            "query": "实际施工人 工程价款优先权，股东出资责任", "days": 7,
            "sources": ["示例权威来源", "无法访问的来源"],
            "keywords": {"破产": ["破产"], "民事诉讼程序": ["案例"]},
        }
        client_factory = httpx.AsyncClient
        with patch.object(main.httpx, "AsyncClient", side_effect=lambda **kwargs: client_factory(
            transport=httpx.MockTransport(respond), **kwargs,
        )):
            response = await endpoints["knowledge_expand_search"](JsonRequest(payload))

        items = {item["url"]: item for item in response["results"]}
        self.assertEqual(set(items), {f"{base}/cases/10001.html", f"{base}/cases/10002.html"})
        self.assertEqual(items[f"{base}/cases/10001.html"]["article_id"], article_id)
        self.assertTrue(all(item["verification_level"] == "content_verified" for item in items.values()))
        statuses = {item["source"]: item["status"] for item in response["sourceStats"]}
        self.assertEqual(statuses["无法访问的来源"], "failed")
        history_id = response["history_id"]
        detail = await endpoints["get_expand_search_history_detail"](history_id)
        self.assertEqual(detail["search_config"]["query"], payload["query"])
        self.assertEqual(detail["search_config"]["days"], 7)
        self.assertEqual(detail["source_stats"], response["sourceStats"])
        self.assertEqual(detail["total_candidates"], response["totalCandidates"])
        self.assertEqual(detail["search_config"]["keywords"], payload["keywords"])
        with main.get_db() as conn:
            conn.execute("UPDATE expand_search_history SET searched_at='2026-11-30 17:00:00' WHERE id=?", (history_id,))
            conn.commit()
        summary = endpoints["knowledge_expand_workspace"]()
        self.assertEqual(summary["recent_history"][0]["id"], history_id)
        self.assertEqual(summary["recent_history"][0]["searched_at"], "2026-12-01 01:00:00")
        self.assertNotIn("source_stats", summary["recent_history"][0])

    async def test_legal_search_dates_validate_before_scanning(self):
        payload = {"query": "匿名争点", "sources": ["已停用的匿名来源"]}
        invalid = [
            {"days": 0}, {"days": True}, {"days": 2.5}, {"days": "bad"},
            {"date_from": "2026-02-30", "date_to": "2026-03-01"}, {"date_from": "2026-02-01"},
        ]
        with patch.object(main.httpx, "AsyncClient", side_effect=AssertionError("Unexpected external request")):
            for params in invalid:
                with self.subTest(params=params), self.assertRaises(HTTPException) as raised:
                    await endpoints["knowledge_expand_search"](JsonRequest({**payload, **params}))
                self.assertEqual(raised.exception.status_code, 400)
            result = await endpoints["knowledge_expand_search"](JsonRequest({
                **payload, "date_from": "2026-2-1", "date_to": "2026-2-3", "days": "obsolete",
            }))
        self.assertEqual(result["search_config"]["date_from"], "2026-02-01")
        self.assertEqual(result["search_config"]["date_to"], "2026-02-03")
        self.assertNotIn("days", result["search_config"])
        self.assertIsNotNone(result["history_id"])
        detail = await endpoints["get_expand_search_history_detail"](result["history_id"])
        self.assertEqual(detail["source_stats"], [{"source": "已停用的匿名来源", "status": "unavailable"}])

    async def test_recent_body_match_beats_expired_title_hits(self):
        older = [
            f'<li><a href="/cases/{number}.html">匿名争点裁判规则</a> 2024-01-01</li>'
            for number in range(10001, 10041)
        ]
        listing = "".join(older + ['<li><a href="/cases/10099.html">法院发布典型案例</a> 2026-12-01</li>'])
        body = "<article>" + "".join(
            f"<p>本案就匿名争点归纳裁判要旨和基本案情，分析第{index}项相关法条、解释与适用法律。</p>"
            for index in range(18)
        ) + "</article>"
        proved = []

        def respond(request):
            self.assertEqual(request.url.host, "example.test")
            if request.url.path == "/index.html":
                return httpx.Response(200, text=listing)
            proved.append(request.url.path)
            return httpx.Response(200, text=body if request.url.path == "/cases/10099.html" else "")

        with main.get_db() as conn:
            conn.execute(
                "INSERT INTO expand_source_overrides(source_id,name,url) VALUES(?,?,?)",
                ("spp_dxal", "匿名发布日期列表", "https://example.test/index.html"),
            )
            conn.commit()
        client_factory = httpx.AsyncClient
        with patch.object(main.httpx, "AsyncClient", side_effect=lambda **kwargs: client_factory(
            transport=httpx.MockTransport(respond), **kwargs,
        )):
            result = await endpoints["knowledge_expand_search"](JsonRequest({
                "query": "匿名争点", "sources": ["匿名发布日期列表"],
                "date_from": "2026-11-25", "date_to": "2026-12-02",
            }))
        self.assertEqual([(item["url"], item["verification_level"]) for item in result["results"]],
                         [("https://example.test/cases/10099.html", "content_verified")])
        self.assertLessEqual(len(proved), 40)

    async def test_scoped_keywords_and_verified_publication_date(self):
        dated, undated = "/cases/10001.html", "/cases/10002.html"
        listing = (
            f'<li><a href="{dated}">法院裁判回应建设工程争议</a> 2026-12-01</li>'
            f'<li><a href="{undated}">法院裁判回应建设工程争议</a></li>'
        )
        key = "<p>本案施工合同于2021-08-15签订，最终审查的是工程价款支付并列明法律责任。</p>"
        analysis = "".join(
            f"<p>第{index}项裁判要旨涉及股权转让、股东会、公司治理、判决、再审和证据规则并说明典型意义。</p>"
            for index in range(18)
        )
        body = "<article>" + key + analysis + "</article>"

        def respond(request):
            self.assertEqual(request.url.host, "example.test")
            self.assertIn(request.url.path, ("/index.html", dated, undated))
            data = listing if request.url.path == "/index.html" else body
            return httpx.Response(200, text=data)

        with main.get_db() as conn:
            conn.execute(
                "INSERT INTO expand_source_overrides(source_id,name,url) VALUES(?,?,?)",
                ("spp_dxal", "匿名近期文章", "https://example.test/index.html"),
            )
            conn.execute(
                "INSERT INTO expand_domain_keywords(domain,keyword,source) VALUES(?,?,?)",
                ("建设工程", "建设工程", "excluded"),
            )
            conn.commit()
        payload = {
            "domains": ["建设工程"], "sources": ["匿名近期文章"],
            "date_from": "2026-11-25", "date_to": "2026-12-02",
        }
        client_factory = httpx.AsyncClient
        with patch.object(main.httpx, "AsyncClient", side_effect=lambda **kwargs: client_factory(
            transport=httpx.MockTransport(respond), **kwargs,
        )):
            result = await endpoints["knowledge_expand_search"](JsonRequest({**payload, "keywords": {"建设工程": ["工程价款"]}}))
            empty = await endpoints["knowledge_expand_search"](JsonRequest({**payload, "keywords": {"建设工程": []}}))
            fallback = await endpoints["knowledge_expand_search"](JsonRequest(payload))
        self.assertEqual([(item["url"], item["domain"], item["date"], item["verification_level"])
                          for item in result["results"]],
                         [("https://example.test" + dated, "建设工程", "2026-12-01", "content_verified")])
        self.assertEqual(empty["results"], [])
        self.assertEqual(empty["search_config"]["keywords"], {"建设工程": []})
        self.assertNotIn("建设工程", fallback["search_config"]["keywords"]["建设工程"])

    async def test_search_dedup_keeps_verified_body_from_static_custom_source(self):
        weak_request_finished = asyncio.Event()
        article = "/cases/10001.html"
        listing = f'<li><a href="{article}">匿名争点裁判规则</a> 2026-12-01</li>'
        body = "<article>" + "".join(
            f"<p>本案针对匿名争点的第{index}个方面说明裁判要旨和基本案情，分析司法解释及适用法律。</p>"
            for index in range(18)
        ) + "</article>"

        async def respond(request):
            self.assertEqual(request.url.host, "example.test")
            if request.url.path == "/first.html":
                return httpx.Response(200, text=listing)
            if request.url.path == "/custom.html":
                await asyncio.wait_for(weak_request_finished.wait(), timeout=1)
                return httpx.Response(200, text=listing)
            self.assertEqual(request.url.path, article)
            if not weak_request_finished.is_set():
                weak_request_finished.set()
                return httpx.Response(200, text="<p>暂未返回正文</p>")
            return httpx.Response(200, text=body)

        with main.get_db() as conn:
            conn.execute(
                "INSERT INTO expand_source_overrides(source_id,name,url) VALUES(?,?,?)",
                ("spp_dxal", "列表来源", "https://example.test/first.html"),
            )
            conn.execute("INSERT INTO expand_custom_sources(name,url) VALUES(?,?)",
                         ("静态自定义来源", "https://example.test/custom.html"))
            conn.commit()
        client_factory = httpx.AsyncClient
        with patch.object(main.httpx, "AsyncClient", side_effect=lambda **kwargs: client_factory(
            transport=httpx.MockTransport(respond), **kwargs,
        )):
            result = await endpoints["knowledge_expand_search"](JsonRequest({
                "query": "匿名争点", "sources": ["列表来源", "静态自定义来源"],
                "date_from": "2026-11-25", "date_to": "2026-12-02",
            }))
        self.assertEqual(result["totalMatched"], 1)
        self.assertEqual([(item["source_name"], item["verification_level"]) for item in result["results"]],
                         [("静态自定义来源", "content_verified")])

    async def test_unavailable_article_body_preserves_other_results_from_the_source(self):
        verified_path = "/cases/10001.html"
        blocked_path = "/cases/10002.html"
        listing = "".join(
            f'<li><a href="{path}">匿名裁判争点{index}</a><time datetime="2026-11-30T17:00:00Z"></time></li>'
            for index, path in enumerate([verified_path, blocked_path], 1)
        )
        body = "<article>" + "".join(
            f"<p>本案关于匿名裁判争点的第{index}项基本案情，解释了裁判要旨、相关法条和适用法律。</p>"
            for index in range(18)
        ) + "</article>"

        def respond(request):
            self.assertEqual(request.url.host, "example.test")
            if request.url.path == "/index.html":
                return httpx.Response(200, text=listing)
            if request.url.path == verified_path:
                return httpx.Response(200, text=body)
            self.assertEqual(request.url.path, blocked_path)
            return httpx.Response(503)

        with main.get_db() as conn:
            conn.execute(
                "INSERT INTO expand_source_overrides(source_id,name,url) VALUES(?,?,?)",
                ("spp_dxal", "匿名入口", "https://example.test/index.html"),
            )
            conn.commit()

        browser_fallback = Mock(side_effect=RuntimeError("模拟浏览器不可用"))
        client_factory = httpx.AsyncClient
        with patch.object(main.httpx, "AsyncClient", side_effect=lambda **kwargs: client_factory(
            transport=httpx.MockTransport(respond), **kwargs,
        )), patch.dict("sys.modules", {
            "playwright.async_api": SimpleNamespace(async_playwright=browser_fallback),
        }):
            result = await endpoints["knowledge_expand_search"](JsonRequest({
                "query": "匿名裁判争点", "sources": ["匿名入口"],
                "date_from": "2026-12-01", "date_to": "2026-12-01",
            }))

        browser_fallback.assert_called_once_with()
        items = {item["url"]: item for item in result["results"]}
        verified_url = "https://example.test" + verified_path
        blocked_url = "https://example.test" + blocked_path
        self.assertEqual(set(items), {verified_url, blocked_url})
        self.assertEqual(items[verified_url]["verification_level"], "content_verified")
        self.assertIn("裁判要旨", items[verified_url]["body_text"])
        self.assertEqual(items[blocked_url]["verification_level"], "source_verified")
        self.assertEqual(items[blocked_url]["body_text"], "")
        self.assertEqual(result["sourceStats"][0]["rejected"]["no_body"], 1)

    async def test_search_list_uses_redirect_base_and_explicit_publication_time(self):
        title = "2021-08-15签约后发生的匿名裁判争点"
        listing = (
            f'<li><a href="cases/10001.html">{title}</a>'
            '<time datetime="2026-11-30T17:00:00Z">12月1日</time></li>'
        )
        body = "<article>" + "".join(
            f"<p>基本案情和裁判要旨的第{index}项内容解释匿名裁判争点、相关法条和适用法律。</p>"
            for index in range(18)
        ) + "</article>"

        def respond(request):
            self.assertEqual(request.url.host, "example.test")
            if request.url.path == "/first.html":
                return httpx.Response(302, headers={"Location": "/published/index.html"})
            if request.url.path == "/published/index.html":
                return httpx.Response(200, text=listing)
            if request.url.path == "/published/cases/10001.html":
                return httpx.Response(200, text=body)
            raise AssertionError(request.url)

        with main.get_db() as conn:
            conn.execute(
                "INSERT INTO expand_source_overrides(source_id,name,url) VALUES(?,?,?)",
                ("spp_dxal", "匿名入口", "https://example.test/first.html"),
            )
            conn.commit()
        client_factory = httpx.AsyncClient
        with patch.object(main.httpx, "AsyncClient", side_effect=lambda **kwargs: client_factory(
            transport=httpx.MockTransport(respond), **kwargs,
        )):
            result = await endpoints["knowledge_expand_search"](JsonRequest({
                "query": "匿名裁判争点", "sources": ["匿名入口"],
                "date_from": "2026-12-01", "date_to": "2026-12-01",
            }))
        self.assertEqual([(item["url"], item["date"], item["verification_level"]) for item in result["results"]],
                         [("https://example.test/published/cases/10001.html", "2026-12-01", "content_verified")])

    async def test_radar_read_scope_remains_exact_across_pages_and_deleted_tasks(self):
        config = {"query": "监测示例"}
        first = await endpoints["create_knowledge_radar"](JsonRequest({"name": "含逗号, 的任务", "search_config": config}))
        second = await endpoints["create_knowledge_radar"](JsonRequest({"name": "另一项监测", "search_config": config}))
        stamp = main._radar_now().isoformat()
        with main.get_db() as conn:
            for index, title in enumerate(("讨论 100% 赔付", "不匹配", "另一条 100% 更新"), 1):
                conn.execute(
                    "INSERT INTO authority_watch_results(id,task_id,title,url,content_hash,created_at) VALUES(?,?,?,?,?,?)",
                    (index, first["id"], title, f"https://example.test/{index}", str(index), stamp),
                )
                conn.execute("INSERT INTO authority_watch_result_tasks VALUES (?,?,?)", (index, first["id"], stamp))
            conn.execute("INSERT INTO authority_watch_result_tasks VALUES (?,?,?)", (3, second["id"], stamp))
            conn.execute(
                "INSERT INTO radar_digests(digest_date,title,markdown,result_ids_json,created_at) VALUES(?,?,?,?,?)",
                (stamp[:10], "示例简报", "简报正文", json.dumps([1, 3]), stamp),
            )
            conn.commit()

        first_page = endpoints["radar_inbox"](task_id=first["id"], q="100%", limit=1, brief=True)
        self.assertEqual((first_page["total"], first_page["unread"], first_page["next_offset"]), (2, 3, 1))
        self.assertEqual(first_page["results"][0]["radar_names"], [first["name"], second["name"]])
        self.assertNotIn("body_text", first_page["results"][0])
        read = endpoints["mark_radar_inbox_read"](RadarReadScope(task_id=first["id"], q="100%"))
        self.assertEqual((read["updated"], read["unread"]), (2, 1))
        self.assertEqual(endpoints["radar_inbox"](status="read")["total"], 2)
        endpoints["delete_knowledge_radar"](first["id"])
        self.assertEqual(endpoints["radar_inbox"](status="all")["total"], 3)
        self.assertEqual(endpoints["radar_inbox"](status="unread")["results"][0]["radar_names"], [])
        summary = endpoints["knowledge_expand_workspace"]()
        self.assertEqual((summary["unread"], summary["latest_digest"]["result_count"]), (1, 2))
        self.assertNotIn("markdown", endpoints["list_radar_digests"](brief=True)["digests"][0])

    async def test_radar_partial_coverage_and_concurrent_check(self):
        task = await endpoints["create_knowledge_radar"](JsonRequest({"name": "示例监测", "search_config": {"query": "裁判规则"}}))
        started, release = asyncio.Event(), asyncio.Event()

        async def collect(config):
            started.set()
            await release.wait()
            return {"results": [], "sourceStats": [
                {"source": "示例来源", "status": "no_candidates"}, {"source": "故障来源", "status": "failed"},
            ]}

        with patch.object(main, "_run_knowledge_expand_internal", side_effect=collect):
            first = asyncio.create_task(endpoints["run_knowledge_radar"](task["id"]))
            await started.wait()
            with self.assertRaises(HTTPException) as raised:
                await endpoints["run_knowledge_radar"](task["id"])
            self.assertEqual(raised.exception.status_code, 409)
            release.set()
            result = await first
        self.assertEqual(result["status"], "partial")
        self.assertIn("故障来源", result["warning"])
        self.assertEqual(endpoints["list_knowledge_radars"]()["radars"][0]["last_status"], "partial")

    async def test_cancelled_radar_check_can_be_reclaimed_by_scheduler(self):
        now = datetime.datetime(2026, 12, 2, 10, 0)
        started = asyncio.Event()

        async def collect(config):
            started.set()
            await asyncio.Future()

        with patch.object(main, "_radar_now", return_value=now):
            task = await endpoints["create_knowledge_radar"](JsonRequest({
                "name": "示例取消检查", "search_config": {"query": "裁判规则"},
            }))
            with patch.object(main, "_run_knowledge_expand_internal", side_effect=collect):
                running = asyncio.create_task(endpoints["run_knowledge_radar"](task["id"]))
                try:
                    await asyncio.wait_for(started.wait(), timeout=2)
                finally:
                    running.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await running
            current = endpoints["list_knowledge_radars"]()["radars"][0]
            self.assertEqual((current["last_status"], current["next_run_at"]), ("idle", now.isoformat()))
            with patch.object(main, "_run_knowledge_expand_internal", new=AsyncMock(return_value={"results": []})):
                retried = await main._run_radar_task(task["id"], scheduled=True)
            self.assertEqual(retried["status"], "success")

    async def test_radar_import_requires_body_and_reports_a_shared_article_id(self):
        article_url = "https://example.test/court/10001.html"
        stamp = main._radar_now().isoformat()
        with main.get_db() as conn:
            for index, url in ((1, article_url), (2, "https://example.test/court/10002.html")):
                conn.execute(
                    """INSERT INTO authority_watch_results(id,title,url,summary,verification_level,content_hash,created_at)
                       VALUES(?,?,?,?,?,?,?)""",
                    (index, "无可获取正文的示例", url, "仅有标题和简短摘要", "source_verified", str(index), stamp),
                )
            article_id = conn.execute(
                "INSERT INTO articles(title,content,source_type,source_url,created_at) VALUES(?,?,?,?,?)",
                ("示例已有的文章", "匿名正文", "url", article_url, stamp),
            ).lastrowid
            conn.commit()
        with patch.object(main, "fetch_webpage", side_effect=ValueError("模拟原文无法取得")) as fetch:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://localhost") as client:
                imported = await client.post("/api/authority-watch/results/1/import")
                fetch.assert_not_called()
                failed = await client.post("/api/authority-watch/results/2/import")
        self.assertEqual(imported.json()["article_id"], article_id)
        self.assertTrue(imported.json()["already_imported"])
        self.assertEqual(failed.status_code, 422)
        self.assertEqual(endpoints["radar_inbox"](status="imported")["total"], 1)
        self.assertEqual(endpoints["radar_inbox"](status="unread")["total"], 1)

    async def test_scheduled_radar_rechecks_due_and_legacy_cannot_delete_running_task(self):
        task = await endpoints["create_knowledge_radar"](JsonRequest({
            "name": "示例关注", "search_config": {"query": "裁判规则"},
        }))
        task_id = task["id"]
        started, release = asyncio.Event(), asyncio.Event()

        async def collect(config):
            started.set()
            await release.wait()
            return {"results": []}

        with patch.object(main, "_run_knowledge_expand_internal", side_effect=collect) as fetch:
            await endpoints["update_knowledge_radar"](task_id, JsonRequest({"enabled": False}))
            self.assertIsNone(await main._run_radar_task(task_id, scheduled=True))
            fetch.assert_not_called()
            await endpoints["update_knowledge_radar"](task_id, JsonRequest({"enabled": True}))
            running = asyncio.create_task(endpoints["run_knowledge_radar"](task_id))
            await started.wait()
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://localhost") as client:
                    response = await client.delete(f"/api/authority-watch/tasks/{task_id}")
                self.assertEqual(response.status_code, 409)
                await endpoints["update_knowledge_radar"](task_id, JsonRequest({"frequency_hours": 48}))
            finally:
                release.set()
                await running
            self.assertIsNone(await main._run_radar_task(task_id, scheduled=True))
            fetch.assert_awaited_once()
        current = endpoints["list_knowledge_radars"]()["radars"][0]
        last_check = datetime.datetime.fromisoformat(current["last_checked_at"])
        due = datetime.datetime.fromisoformat(current["next_run_at"])
        self.assertAlmostEqual((due - last_check).total_seconds(), 48 * 3600, delta=5)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://localhost") as client:
            response = await client.delete(f"/api/authority-watch/tasks/{task_id}")
            self.assertEqual(response.status_code, 200)
            self.assertEqual((await client.get("/api/authority-watch/tasks")).json()["tasks"], [])
        self.assertEqual(endpoints["list_knowledge_radars"]()["radars"], [])

    async def test_replaced_run_cannot_store_results_or_change_new_run_state(self):
        task = await endpoints["create_knowledge_radar"](JsonRequest({
            "name": "示例任务", "search_config": {"query": "审查意见"},
        }))
        started, release = asyncio.Event(), asyncio.Event()

        async def collect(config):
            started.set()
            await release.wait()
            return {"results": [{"url": "https://example.test/superseded", "title": "上次检查的结果"}]}

        with patch.object(main, "_run_knowledge_expand_internal", side_effect=collect):
            running = asyncio.create_task(endpoints["run_knowledge_radar"](task["id"]))
            await started.wait()
            with main.get_db() as conn:
                conn.execute(
                    "UPDATE authority_watch_tasks SET updated_at=? WHERE id=?",
                    ("2099-01-01T08:00:00", task["id"]),
                )
                conn.commit()
            release.set()
            with self.assertRaises(HTTPException) as raised:
                await running
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(endpoints["radar_inbox"](status="all")["total"], 0)
        self.assertEqual(endpoints["list_knowledge_radars"]()["radars"][0]["last_status"], "running")

    async def test_distinct_company_events_can_share_an_original_url(self):
        task = await endpoints["create_knowledge_radar"](JsonRequest({
            "name": "示例企业", "search_config": {"mode": "finchina", "companies": ["匿名示例有限公司"]},
        }))
        url = "https://example.test/disclosure"
        items = [{
            "title": title, "url": url, "date": "2026-12-01", "body_text": "不同的企业披露事项",
            "verification_level": "structured_data",
        } for title in ("披露 A", "披露 B")]
        with main.get_db() as conn:
            cur = conn.execute(
                """INSERT INTO authority_watch_results(title,url,published_at,body_text,verification_level,content_hash,created_at)
                   VALUES(?,?,?,?,?,?,?)""",
                ("披露 A", url, "2026-12-01", items[0]["body_text"], "structured_data", main.compute_hash(url), main._radar_now().isoformat()),
            )
            previous_id = cur.lastrowid
            conn.commit()
        with patch.object(main, "query_company_intelligence", new=AsyncMock(return_value={"results": items})):
            self.assertEqual((await endpoints["run_knowledge_radar"](task["id"]))["inserted"], 1)
            self.assertEqual((await endpoints["run_knowledge_radar"](task["id"]))["inserted"], 0)
        archived = {row["title"]: row["id"] for row in endpoints["radar_inbox"](status="all")["results"]}
        self.assertEqual(set(archived), {"披露 A", "披露 B"})
        self.assertEqual(archived["披露 A"], previous_id)

    async def test_mark_all_excludes_new_arrivals_since_the_displayed_count(self):
        with main.get_db() as conn:
            def add(title):
                conn.execute(
                    "INSERT INTO authority_watch_results(title,url,content_hash,created_at) VALUES(?,?,?,?)",
                    (title, f"https://example.test/{title}", title, main._radar_now().isoformat()),
                )
                conn.commit()

            add("第一条动态")
            snapshot = endpoints["radar_inbox"]()
            add("第二条动态")
        read = endpoints["mark_radar_inbox_read"](RadarReadScope(through_result_id=snapshot["newest_id"]))
        self.assertEqual((read["updated"], read["unread"]), (1, 1))
        self.assertEqual(endpoints["radar_inbox"]()["results"][0]["title"], "第二条动态")

    async def test_digest_covers_delayed_schedule_and_only_sends_once_after_accepted(self):
        now = datetime.datetime(2026, 12, 2, 14, 0)
        first = await endpoints["create_knowledge_radar"](JsonRequest({
            "name": "可发送的任务", "search_config": {"query": "示例一"}, "delivery_channels": ["in_app", "feishu"],
        }))
        second = await endpoints["create_knowledge_radar"](JsonRequest({
            "name": "应用内任务", "search_config": {"query": "示例二"},
        }))
        morning = "2026-12-01T09:00:00"
        with main.get_db() as conn:
            conn.execute(
                "INSERT INTO radar_digests(digest_date,title,markdown,created_at) VALUES(?,?,?,?)",
                ("2026-12-01", "昨日简报", "摘要", morning),
            )
            for task, title in ((first, "可外发的动态"), (second, "应用内专属动态")):
                cur = conn.execute(
                    "INSERT INTO authority_watch_results(title,url,content_hash,created_at) VALUES(?,?,?,?)",
                    (title, "https://example.test/notice", title, "2026-12-01T09:30:00"),
                )
                conn.execute("INSERT INTO authority_watch_result_tasks VALUES(?,?,?)",
                             (cur.lastrowid, task["id"], "2026-12-01T09:30:00"))
            conn.commit()
        sent = []

        def response(request):
            self.assertEqual(request.url.host, "example.test")
            saved = endpoints["list_radar_digests"](brief=True)["digests"][0]
            self.assertEqual(saved["feishu_status"], "sending")
            sent.append(json.loads(request.content)["content"]["text"])
            return httpx.Response(200, json={"code": 9499 if len(sent) == 1 else 0})

        factory = httpx.AsyncClient
        with patch.object(main, "_radar_now", return_value=now), \
             patch.multiple(main, DEEPSEEK_API_KEY="", SILICONFLOW_API_KEY="", SCNET_API_KEY="", ARK_API_KEY=""), \
             patch.dict(main.os.environ, {"FEISHU_RADAR_WEBHOOK_URL": "https://example.test/webhook"}), \
             patch.object(main.httpx, "AsyncClient", side_effect=lambda **kwargs: factory(
                 transport=httpx.MockTransport(response), **kwargs,
             )):
            rejected = await main._store_daily_radar_digest(force=True)
            self.assertEqual(rejected["feishu_status"], "failed")
            self.assertEqual(len(json.loads(rejected["result_ids_json"])), 2)
            endpoints["mark_radar_digest_read"](rejected["id"])
            accepted = await main._store_daily_radar_digest(force=True)
            self.assertEqual((accepted["feishu_status"], accepted["is_read"]), ("sent", 1))
            repeated = await main._store_daily_radar_digest(force=True)
            self.assertEqual((repeated["id"], repeated["is_read"]), (accepted["id"], 1))
        self.assertEqual(len(sent), 2)
        self.assertTrue(all("可外发的动态" in payload and "应用内专属动态" not in payload for payload in sent))
        detail = endpoints["get_radar_digest"](accepted["id"], brief=True)
        self.assertNotIn("body_text", detail["results"][0])
        self.assertIn("body_text", endpoints["get_radar_digest"](accepted["id"])["results"][0])
        with main.get_db() as conn:
            conn.execute("UPDATE radar_digests SET created_at=?,is_read=0 WHERE id=?", ("2026-12-02T17:00:00", accepted["id"]))
            conn.commit()
        with self.assertRaises(HTTPException) as stale:
            endpoints["mark_radar_digest_read"](accepted["id"], through_created_at=detail["created_at"])
        self.assertEqual(stale.exception.status_code, 409)
        self.assertEqual(endpoints["get_radar_digest"](accepted["id"], brief=True)["is_read"], 0)


class ExploreEnterpriseCoverageTests(unittest.IsolatedAsyncioTestCase):
    async def test_partial_category_distinguishes_empty_scope_from_unavailable(self):
        executor = AsyncMock(side_effect=[
            finchina_mcp.FinChinaError("暂不可用"), {"data": {"summary": {"total_records": "0"}}},
        ])
        with patch.object(finchina_mcp, "_execute_tool", executor):
            package = await finchina_mcp.query_company_intelligence(["匿名示例科技有限公司"], ["ownership"])
        self.assertEqual(package["coverage_status"], "partial")
        self.assertEqual(package["coverage"]["ownership"], {"status": "partial", "returned": 0, "provider_total": 0})
        self.assertEqual(package["undated_categories"], ["ownership"])

    async def test_malformed_rows_do_not_create_risk_signals_or_discard_other_projects(self):
        valid = {"data": {"records": {
            "headInfo": [{"field": "企业名称"}, {"field": "变更时间"}, {"field": "变更项目"}],
            "data": [["匿名示例科技有限公司", "2026-12-01", "登记事项"], ["", "", ""]],
        }}}
        name_only = {"data": {"records": {"headInfo": [{"field": "企业名称"}], "data": [["匿名示例科技有限公司"]]}}}
        malformed = {"data": {"records": {"headInfo": [], "data": [["缺少字段"]]}}}

        async def execute(tool, arguments):
            return {"get_company_business_registration_changes": valid,
                    "get_company_dishonest_debtor_details": name_only}.get(tool, malformed)

        with patch.object(finchina_mcp, "_execute_tool", side_effect=execute):
            package = await finchina_mcp.query_company_intelligence(["匿名示例科技有限公司"], ["penalty", "dishonest", "changes"])

        self.assertEqual([event["category"] for event in package["results"]], ["changes"])
        self.assertEqual(package["coverage_status"], "partial")
        self.assertEqual(package["coverage"]["dishonest"]["status"], "failed")
        self.assertEqual(package["coverage"]["penalty"]["status"], "failed")
        self.assertEqual(package["coverage"]["changes"]["status"], "partial")
        self.assertEqual(package["risk_counts"]["critical"], 0)

    async def test_result_limit_applies_to_all_subtypes_of_one_project(self):
        def payload(day, label):
            return {"data": {"records": {
                "headInfo": [{"field": "企业名称"}, {"field": "更新日期"}, {"field": "受益所有人"}],
                "data": [["匿名示例科技有限公司", day, label]],
            }}}

        with patch.object(finchina_mcp, "_execute_tool", side_effect=[
            payload("2026-11-01", "匿名甲"), payload("2026-12-01", "匿名乙"),
        ]):
            package = await finchina_mcp.query_company_intelligence(["匿名示例科技有限公司"], ["ownership"], limit_per_category=1)

        self.assertEqual([event["date"] for event in package["results"]], ["2026-12-01"])
        self.assertEqual(package["coverage"]["ownership"], {"status": "available", "returned": 1, "provider_total": 2})

    async def test_explicitly_empty_project_selection_does_not_call_default_projects(self):
        with patch.object(finchina_mcp, "_execute_tool", new_callable=AsyncMock) as execute, \
             self.assertRaises(HTTPException) as failure:
            await endpoints["knowledge_expand_enterprise_intelligence"](JsonRequest({"companies": ["匿名公司"], "categories": []}))

        self.assertEqual(failure.exception.status_code, 400)
        execute.assert_not_awaited()

    def test_archive_options_keep_organization_metadata_across_both_archives(self):
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        directory = contexts.enter_context(tempfile.TemporaryDirectory())
        contexts.enter_context(patch.object(main, "DB_PATH", Path(directory) / "anonymous-enterprise.db"))
        code = "91310101MA1TENTQ6X"
        with main.get_db() as conn:
            conn.executescript("""
                CREATE TABLE case_manager_clients(id INTEGER PRIMARY KEY, name TEXT, identity_code TEXT,
                    industry TEXT, region TEXT, updated_at TEXT, client_type TEXT);
                CREATE TABLE case_manager_opponents(id INTEGER PRIMARY KEY, name TEXT, identity_code TEXT,
                    industry TEXT, region TEXT, updated_at TEXT, opponent_type TEXT);
            """)
            conn.executemany("INSERT INTO case_manager_clients VALUES(?,?,?,?,?,?,?)", [
                (1, " 匿名示例有限公司 ", "", "", "", "2026-12-01", "单位"),
                (2, " 匿名甲 ", "000000190001010000", "", "", "2026-12-02", "自然人"),
            ])
            conn.execute("INSERT INTO case_manager_opponents VALUES(?,?,?,?,?,?,?)", (
                1, "匿名示例有限公司", " " + code.lower() + " ", "", "", "2026-11-01", "单位",
            ))
            conn.commit()
        recent = endpoints["knowledge_expand_enterprise_options"]()
        self.assertEqual(recent["total"], 1)
        self.assertEqual(recent["companies"][0]["identity_code"], code)
        self.assertEqual(recent["companies"][0]["library"], "客户信息库、对方信息库")
        exact = endpoints["knowledge_expand_enterprise_options"](code.lower())
        self.assertEqual([company["name"] for company in exact["companies"]], ["匿名示例有限公司"])

    def test_provider_stream_progress_and_tool_failure_are_distinct(self):
        progress = 'data: {"jsonrpc":"2.0","method":"notifications/progress","params":{}}'
        complete = 'data: {"jsonrpc":"2.0","id":1,\ndata: "result":{"structuredContent":{"status":{"code":0},"data":{}}}}'
        response = httpx.Response(200, text=f"{progress}\n\n{complete}\n\n{progress}", request=httpx.Request("POST", "https://example.test"))
        self.assertEqual(finchina_mcp._decode_mcp_response(response)["status"]["code"], 0)
        failure = httpx.Response(200, json={"result": {"isError": True, "content": [{"type": "text", "text": "匿名工具失败"}]}},
                                 request=httpx.Request("POST", "https://example.test"))
        with self.assertRaisesRegex(finchina_mcp.FinChinaError, "匿名工具失败"):
            finchina_mcp._decode_mcp_response(failure)
