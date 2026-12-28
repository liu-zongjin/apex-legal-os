"""Anonymous case research with mocked provider boundaries. No chargeable calls."""
import asyncio
import io
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI
from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import parse_xml
from docx.oxml.ns import qn

from backend import case_search_channels as channels, main, yuandian_mcp
from backend.case_research import search_cases_structured
from backend.case_search_report import report_draft, render_report
from backend.public_case_answer import answer_public_cases

NUMBER = "（2024）示民终9号"
QUESTION = "仅凭签收单且没有验收记录不能证明交付，找支持案例"
HOLDING = "仅凭签收单，尚不足以证明卖方完成交付。"
PLAN = {"groups": [["交付"], ["签收单"]], "queries": ["签收单 交付"],
        "paths": [{"required_facts": ["签收单", "未验收"], "queries": ["签收单 交付"]}]}
EMPTY = {"cases": [], "retrieval_runs": [{"source": "wikisource"}], "errors": []}


def vendor_payload(number=NUMBER, **extra):
    item = {"案号": number, "案名": "甲与乙买卖合同纠纷案", "法院": "示例市中级人民法院",
            "裁判日期": "2024-02-10", "裁判依据片段": "本院认为，" + HOLDING, **extra}
    return {"result": json.dumps({"案例": [item]}, ensure_ascii=False)}


async def research(*providers, public=False, replies=()):
    outputs = iter([PLAN, *replies])

    async def model(*args, **kwargs):
        return json.dumps(next(outputs, {}), ensure_ascii=False), "fixture"

    return await answer_public_cases(QUESTION, "fixture", None, None, resolve=AsyncMock(return_value=QUESTION),
                                     call_plan=model, extract=lambda raw: (raw, "", ""), call_answer=AsyncMock(),
                                     progress=lambda *a, **kw: None, case_providers=providers, include_public=public)


class ConsentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = FastAPI()
        app.get("/api/ai-ask/case-sources")(main.standalone_case_sources)
        app.post("/api/ask")(main.ask_question)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)
        self.form = dict(question="匿名争议", model="deepseek-flash", source_mode="public_web_cases",
                         memory_enabled="false")

    async def test_options_only_expose_case_status_and_obey_strategy(self):
        def fixture(server):
            return dict(name=server["name"], configured=server["id"] != "pkulaw_case",
                        usable=server["id"] != "pkulaw_case", key_masked="private", url="private")
        config = {"config": {"routing": {"allowed_sources": ["aluris", "pkulaw_case", "yuandian_case"]}}}
        with patch.object(main, "ai_strategy_snapshot", return_value=config), \
                patch.object(channels.mcp_manager, "_server_payload", side_effect=fixture):
            response = await self.client.get("/api/ai-ask/case-sources")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("private", response.text)
        rows = response.json()["sources"]
        self.assertEqual([r["id"] for r in rows], list(channels.CASE_DATABASES))
        self.assertEqual([r["id"] for r in rows if r["usable"]], ["aluris", "yuandian_case"])
        self.assertFalse(rows[2]["configured"])
        self.assertFalse(rows[3]["allowed"])

    async def test_no_implicit_or_partial_consent_and_no_paid_defaults(self):
        options = {"sources": [{"id": "aluris", "usable": True}, {"id": "qcc_case", "usable": False}]}
        with patch.object(main, "standalone_case_sources", return_value=options) as config, \
                patch("backend.user_memory.snapshot", return_value={"enabled": False, "items": []}), \
                patch("backend.public_case_answer.answer_public_cases", new=AsyncMock(return_value={"answer": "已完成"})) as answer:
            response = await self.client.post("/api/ask", data=self.form)
            self.assertEqual(response.status_code, 200, response.text)
            config.assert_not_called()
            self.assertNotIn("case_providers", answer.await_args.kwargs)
            answer.reset_mock()
            for mode, key, consent, status in [
                    ("mcp", "aluris", "false", 409), ("both", "aluris,qcc_case", "true", 409),
                    ("both", "unknown", "true", 400), ("mcp", "yuandian_law", "true", 400),
                    ("public", "aluris", "true", 400), ("mcp", "", "true", 400)]:
                with self.subTest(mode=mode, key=key):
                    response = await self.client.post("/api/ask", data=dict(
                        self.form, case_channel=mode, case_mcp_sources=key, case_mcp_consent=consent))
                    self.assertEqual(response.status_code, status, response.text)
            answer.assert_not_awaited()
            for mode in ("mcp", "both"):
                response = await self.client.post("/api/ask", data=dict(
                    self.form, case_channel=mode, case_mcp_sources="aluris,aluris", case_mcp_consent="true"))
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(answer.await_args.kwargs["case_providers"], ("aluris",))
                self.assertEqual(answer.await_args.kwargs["include_public"], mode == "both")


class DatabaseResearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_public_search_for_mcp_and_summaries_never_become_holdings(self):
        qcc = "【普通】\n" + json.dumps({"案例列表": [{"案件标题": "甲案", "案号": "（2024）示民终5号",
                                                       "案例摘要": "本院认为，" + HOLDING}]})
        aluris = "## 1. 乙案\n来源：公报案例  |  案号：（2024）示民终6号\n\n裁判规则：" + HOLDING
        with patch("backend.aluris_mcp.call_aluris_tool", AsyncMock(return_value=aluris)) as first, \
                patch("backend.aluris_mcp._search_gongbao_exact_case", AsyncMock()) as gazette, \
                patch("backend.pkulaw_mcp.search_cases", AsyncMock(return_value=vendor_payload(原文链接="javascript:alert(1)"))) as second, \
                patch("backend.qcc_mcp.search_cases", AsyncMock(return_value=qcc)) as third, \
                patch("backend.yuandian_mcp.research_cases", AsyncMock(return_value=vendor_payload())) as fourth, \
                patch("backend.public_case_web.search_public_cases", AsyncMock()) as web, \
                patch("backend.case_research.verify_case_source", AsyncMock()) as fetch:
            result = await research(*channels.CASE_DATABASES)
        for call in (first, second, third, fourth):
            call.assert_awaited_once()
        for call in (gazette, web, fetch):
            call.assert_not_awaited()
        self.assertFalse(result["case_search_offer"])
        self.assertFalse(result["web_search_used"])
        self.assertEqual(result["external_sources"], [])
        self.assertEqual(result["case_research"]["cases"], [])
        self.assertIn("专业数据库线索", result["answer"])
        self.assertNotIn("javascript:", result["answer"])
        for n in (5, 6, 9):
            self.assertEqual(result["answer"].count(f"示民终{n}号"), 1)

    async def test_matched_detail_runs_grounding_and_report_without_web(self):
        item = dict(index=0, path_id="p0", stance="analogy", point="签收单不能单独证明交付。",
                    difference="此案未查明是否验收。", quote=HOLDING, fact_checks=[])
        replies = [{"cases": [item]}, {"reviews": [dict(index=0, verdict="analogous", quote=HOLDING)]}]
        payload = vendor_payload(同案详情原文=True, 裁判日期="2024年2月10日")
        with patch("backend.yuandian_mcp.research_cases", AsyncMock(return_value=payload)), \
                patch("backend.public_case_web.search_public_cases", AsyncMock()) as web, \
                patch("backend.case_research.verify_case_source", AsyncMock()) as fetch:
            result = await research("yuandian_case", replies=replies)
        web.assert_not_awaited()
        fetch.assert_not_awaited()
        self.assertEqual(result["case_research"]["coverage"]["counts"]["analogy"], 1, result["research_trace"])
        self.assertNotIn("[查看原文]()", result["answer"])
        self.assertEqual(result["external_sources"][0]["source_type"], "case_mcp")
        saved = {"question": QUESTION, "context": {"type": "public_web_cases"}, "sources": result["external_sources"]}
        draft = report_draft(saved)
        self.assertEqual(draft["cases"][0]["number"], NUMBER)
        self.assertEqual(draft["cases"][0]["excerpt"], HOLDING)
        self.assertEqual(draft["cases"][0]["date"], "2024-02-10")
        self.assertTrue(draft["cases"][0]["database_excerpt"])
        draft["cases"][0]["database_excerpt"] = False
        doc = Document(io.BytesIO(render_report(saved, dict(draft, opinion="缺少验收记录。"))))
        # The server's source qualification must survive a tampered draft,
        # as a Word comment attached to this case's digest only.
        digest = doc.tables[0].cell(5, 1)
        self.assertIn(item["point"], digest.text)
        self.assertNotIn("专业法律数据库同案详情节选", doc._element.xml)
        self.assertNotIn("全文待核", doc._element.xml)
        refs = digest._tc.xpath(".//w:commentReference")
        self.assertEqual(len(refs), 1)
        comment_id = refs[0].get(qn("w:id"))
        self.assertIsNotNone(comment_id)
        for tag in ("commentRangeStart", "commentRangeEnd"):
            self.assertEqual([node.get(qn("w:id")) for node in digest._tc.xpath(".//w:" + tag)], [comment_id])
        comments = parse_xml(doc.part.part_related_by(RT.COMMENTS).blob)
        notes = ["".join(t.text or "" for t in c.iter(qn("w:t")))
                 for c in comments if c.get(qn("w:id")) == comment_id]
        self.assertEqual(notes, ["据专业法律数据库同案详情节选，裁判全文待核。"])
        self.assertTrue(any(HOLDING in p.text for p in doc.paragraphs))
        self.assertFalse(any("全文待核" in p.text for p in doc.paragraphs))

    async def test_detail_must_match_and_not_inherit_text_from_search_hit(self):
        row = dict(ah=NUMBER, _source_kind="ptal", content="本院认为，" + HOLDING)
        for fields, ok in [({"ah": "（2023）示民终2号", "content": row["content"]}, False),
                           ({"ah": NUMBER}, False), ({"ah": NUMBER, "content": row["content"]}, True)]:
            with patch.object(yuandian_mcp, "call_yuandian_tool", AsyncMock(return_value=json.dumps({"data": [fields]}))):
                result = await yuandian_mcp._verify_case_detail(row, [])
                self.assertEqual(result["_matched_detail_text"], ok)
                self.assertEqual(result["ah"], NUMBER)

    async def test_only_public_gets_automatic_offer_and_no_paid_second_round(self):
        more = {"paths": [{"id": "p0", "queries": ["送货凭证 交货"]}]}
        with patch("backend.public_case_web.search_public_cases", AsyncMock(return_value=EMPTY)) as web, \
                patch("backend.pkulaw_mcp.search_cases", AsyncMock(return_value=vendor_payload())) as pku, \
                patch("backend.qcc_mcp.search_cases", AsyncMock(side_effect=RuntimeError("secret URL"))) as qcc:
            public = await research(public=True, replies=[more])
            self.assertIn("直接支持", public["case_search_offer"])
            pku.assert_not_awaited()
            qcc.assert_not_awaited()
            web.reset_mock()
            mixed = await research("pkulaw_case", "qcc_case", public=True, replies=[more])
            self.assertEqual(web.await_count, 2)
            pku.assert_awaited_once()
            qcc.assert_awaited_once()
        self.assertTrue(mixed["web_search_used"])
        self.assertFalse(mixed["case_search_offer"])
        self.assertNotIn("secret URL", str(mixed))
        self.assertIn("企查查", "".join(mixed["warnings"]))
        self.assertIn(NUMBER, mixed["answer"])

    async def test_cancellation_reaches_provider(self):
        started, stopped = asyncio.Event(), asyncio.Event()

        async def waiting(*a, **kw):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()
        with patch("backend.qcc_mcp.search_cases", waiting):
            task = asyncio.create_task(research("qcc_case"))
            await asyncio.wait_for(started.wait(), 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertTrue(stopped.is_set())

    async def test_independent_timeouts_retain_other_channel(self):
        with patch("backend.public_case_web.search_public_cases", AsyncMock(side_effect=asyncio.TimeoutError)), \
                patch("backend.pkulaw_mcp.search_cases", AsyncMock(return_value=vendor_payload())) as pku:
            result = await research("pkulaw_case", public=True)
        pku.assert_awaited_once()
        self.assertIn(NUMBER, result["answer"])
        self.assertIn("公开检索超时", str(result["research_trace"]))
        case = dict(title="示例", case_number=NUMBER, source_kind="public_web", body_fetched=True, source="公开存档",
                    source_url="https://example.invalid/example", holding=HOLDING, retrieved_by=["public"])
        web_result = dict(EMPTY, cases=[case])
        with patch("backend.public_case_web.search_public_cases", AsyncMock(return_value=web_result)), \
                patch("backend.pkulaw_mcp.search_cases", AsyncMock(side_effect=asyncio.TimeoutError)):
            result = await search_cases_structured(QUESTION, sources=("wikisource",), case_providers=("pkulaw_case",),
                                                   query_plan={"semantic_review": True})
        self.assertEqual(result["cases"][0]["case_number"], NUMBER)
        self.assertEqual(result["errors"][0]["channel"], "mcp")

    async def test_mixed_search_merges_by_number_without_importing_a_digest_into_public_text(self):
        case = dict(title="示例", case_number=NUMBER, source_kind="public_web", body_fetched=True, source="公开存档",
                    source_url="https://example.invalid/example", holding=HOLDING, retrieved_by=["public"])
        with patch("backend.public_case_web.search_public_cases", AsyncMock(return_value=dict(EMPTY, cases=[case]))), \
                patch("backend.pkulaw_mcp.search_cases", AsyncMock(return_value=vendor_payload(裁判观点="未经核实的摘要"))):
            result = await search_cases_structured(QUESTION, sources=("wikisource",), case_providers=("pkulaw_case",),
                                                   query_plan={"semantic_review": True})
        self.assertEqual(len(result["cases"]), 1)
        self.assertEqual(result["cases"][0]["source_kind"], "public_web")
        self.assertEqual(result["cases"][0]["retrieved_by"], ["pkulaw_case", "public"])
        self.assertNotIn("未经核实的摘要", str(result["cases"]))
        self.assertFalse(result["database_leads"])

    async def test_mcp_candidates_respect_requested_docket(self):
        with patch("backend.yuandian_mcp.research_cases", AsyncMock(return_value=vendor_payload())):
            result = await search_cases_structured("（2024）示民终7号", sources=(), case_providers=("yuandian_case",),
                                                   query_plan={"semantic_review": True})
        self.assertEqual(result["database_leads"], [])
