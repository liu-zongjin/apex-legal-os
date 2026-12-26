import json
import unittest
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from backend import ask_company_evidence, ask_legal_evidence, ai_context, main
from backend.ai_strategy import DEFAULT_STRATEGY


def ai_json(payload):
    return {
        "choices": [{
            "message": {"content": json.dumps(payload, ensure_ascii=False)},
            "finish_reason": "stop",
        }]
    }


def ask_with_strategy(allowed_sources, *, max_auto_sources=1, mandatory=None):
    config = deepcopy(DEFAULT_STRATEGY)
    config["routing"]["allowed_sources"] = allowed_sources
    config["routing"]["max_auto_sources"] = max_auto_sources
    if mandatory is not None:
        config["routing"]["mandatory"] = mandatory
    return {"id": 1, "version_label": "测试策略", "config": config}


class AutoMCPRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_company_name_skips_remote_enterprise_planner(self):
        with patch.object(
            main,
            "_call_ai_with_fallback",
            new=AsyncMock(side_effect=AssertionError("不应调用远程规划器")),
        ):
            plan = await main._plan_enterprise_mcp_query(
                "我是化州市恒邦能源有限公司的债权人，请查询其失信、被执行和终本信息"
            )
        self.assertEqual(plan["company_name"], "化州市恒邦能源有限公司")
        self.assertEqual(plan["intent"], "company_risk")

    async def test_invoice_question_cannot_omit_qcc_company(self):
        with patch.object(
            main,
            "_call_ai_with_fallback",
            new=AsyncMock(return_value=(ai_json({"sources": [], "reason": ""}), "model")),
        ):
            selected = await main._plan_auto_mcp_sources("佛山市新一建贸易有限公司的发票信息")
        self.assertEqual(selected, {"qcc_company"})

    def test_enterprise_comparison_mandatory_sources_cover_history_and_people(self):
        mandatory = {
            "company_info": ["qcc_company"],
            "company_history": ["qcc_history"],
            "company_people": ["qcc_executive"],
            "company_risk": ["qcc_risk"],
        }
        selected = main._mandatory_auto_mcp_sources(
            "对比A有限公司、B有限公司的所有工商登记信息、历史沿革和交叉任职人员",
            mandatory,
        )
        self.assertEqual(selected, ["qcc_company", "qcc_history", "qcc_executive"])

    async def test_auto_planner_keeps_all_three_comparison_dimensions(self):
        with patch.object(
            main,
            "_call_ai_with_fallback",
            new=AsyncMock(return_value=(ai_json({"sources": [], "reason": ""}), "model")),
        ):
            selected = await main._plan_auto_mcp_sources(
                "对比A有限公司、B有限公司的所有工商登记信息、历史沿革和交叉任职人员",
                allowed_sources={"qcc_company", "qcc_history", "qcc_executive"},
                max_sources=3,
                mandatory={
                    "company_info": ["qcc_company"],
                    "company_history": ["qcc_history"],
                    "company_people": ["qcc_executive"],
                },
            )
        self.assertEqual(selected, {"qcc_company", "qcc_history", "qcc_executive"})

    async def test_multi_select_routes_only_inside_user_allowed_sources(self):
        with patch.object(
            main,
            "_call_ai_with_fallback",
            new=AsyncMock(return_value=(ai_json({"sources": ["qcc_company", "finchina"]}), "model")),
        ):
            selected = await main._plan_auto_mcp_sources(
                "查询企业基本情况",
                allowed_sources={"finchina", "qcc_risk"},
            )
        self.assertEqual(selected, {"finchina"})

    async def test_empty_allow_list_disables_planner_and_legacy_case_and_law_fallbacks(self):
        providers = (
            "search_cases_structured", "search_authoritative_cases", "_national_law_qa_context",
            "research_yuandian_mcp_cases", "search_pkulaw_mcp_cases",
            "search_yuandian_mcp_laws", "search_pkulaw_mcp_laws", "_call_ai_with_fallback",
        )
        with TemporaryDirectory() as temp, ExitStack() as stack:
            stack.enter_context(patch.object(main, "DB_PATH", Path(temp) / "routing.db"))
            stack.enter_context(patch.object(ai_context, "CALL_AI", None))
            stack.enter_context(patch.object(main, "ai_strategy_snapshot", return_value=ask_with_strategy([])))
            stack.enter_context(patch.object(main, "_case_search_source_preference", return_value="mcp"))
            stack.enter_context(patch.object(main, "_plan_ask_intent", new=AsyncMock(return_value={"status": "skipped"})))
            stack.enter_context(patch.object(main, "_call_ai_answer_with_continuation", new=AsyncMock(return_value=("测试回答", None, "fixture"))))
            unselected = [stack.enter_context(patch.object(
                main if provider.startswith("_") else ask_legal_evidence, provider, new=AsyncMock(return_value="")
            )) for provider in providers]
            main.init_db()
            self.assertEqual(await main._plan_auto_mcp_sources("查询甲公司和乙公司的工商信息", allowed_sources=set()), set())
            result = await main.ask_question(
                question="检索建设工程案件的相关案例和司法解释规定", source_mode="hybrid",
                case_search=True, memory_enabled=False,
            )
            self.assertEqual(result["answer"], "测试回答")
            for called in unselected:
                called.assert_not_awaited()

    async def test_manual_multi_select_uses_both_sources_without_automatic_dependencies(self):
        strategy = ask_with_strategy(
            ["aluris", "qcc_company", "qcc_history", "qcc_executive", "qcc_risk"],
            mandatory={"company_info": ["qcc_risk"]},
        )
        with TemporaryDirectory() as temp, ExitStack() as stack:
            stack.enter_context(patch.object(main, "DB_PATH", Path(temp) / "routing.db"))
            stack.enter_context(patch.object(ai_context, "CALL_AI", None))
            stack.enter_context(patch.object(main, "ai_strategy_snapshot", return_value=strategy))
            stack.enter_context(patch.object(main, "_case_search_source_preference", return_value="public_web"))
            stack.enter_context(patch.object(main, "_plan_ask_intent", new=AsyncMock(return_value={"status": "skipped"})))
            stack.enter_context(patch.object(main, "_plan_enterprise_mcp_query", new=AsyncMock(return_value={"company_name": "甲有限公司"})))
            stack.enter_context(patch.object(ask_company_evidence, "qcc_extract_company_names", return_value=["甲有限公司", "乙有限公司"]))
            stack.enter_context(patch.object(main, "_call_ai_answer_with_continuation", new=AsyncMock(return_value=("测试回答", None, "fixture"))))
            cases = stack.enter_context(patch.object(ask_legal_evidence, "search_cases_structured", new=AsyncMock(return_value={"result": "模拟案例"})))
            company = stack.enter_context(patch.object(ask_company_evidence, "search_qcc_mcp_company", new=AsyncMock(return_value="模拟工商信息")))
            automatic_providers = ("_plan_auto_mcp_sources", "search_qcc_mcp_history", "search_qcc_mcp_executive", "search_qcc_mcp_risk")
            unselected = [stack.enter_context(patch.object(
                main if provider == "_plan_auto_mcp_sources" else ask_company_evidence, provider, new=AsyncMock(return_value="")
            )) for provider in automatic_providers]
            main.init_db()
            result = await main.ask_question(
                question="对比甲有限公司和乙有限公司的工商登记信息、历史沿革和交叉任职人员",
                source_mode="mcp:aluris,qcc_company", memory_enabled=False,
            )
            self.assertEqual(result["answer"], "测试回答")
            cases.assert_awaited_once()
            self.assertEqual(cases.await_args.kwargs["sources"], ["aluris"])
            company.assert_awaited_once()
            for called in unselected:
                called.assert_not_awaited()

    async def test_automatic_case_preference_controls_requests_and_source_labels(self):
        intent = {"status": "skipped", "task_kind": "research", "sources": ["aluris", "qcc_case"]}
        for preference, sources, labels in (
            ("public_web", ["wikisource"], ["公开互联网案例"]),
            ("both", ["aluris", "wikisource"], ["法随·案例库 MCP", "公开互联网案例"]),
        ):
            with self.subTest(preference=preference), TemporaryDirectory() as temp, ExitStack() as stack:
                stack.enter_context(patch.object(main, "DB_PATH", Path(temp) / "routing.db"))
                stack.enter_context(patch.object(ai_context, "CALL_AI", None))
                stack.enter_context(patch.object(main, "ai_strategy_snapshot", return_value=ask_with_strategy(["aluris", "qcc_case"])))
                stack.enter_context(patch.object(main, "_case_search_source_preference", return_value=preference))
                stack.enter_context(patch.object(main, "_plan_ask_intent", new=AsyncMock(return_value=intent)))
                stack.enter_context(patch.object(main, "_call_ai_answer_with_continuation", new=AsyncMock(return_value=("测试回答", None, "fixture"))))
                cases = stack.enter_context(patch.object(ask_legal_evidence, "search_cases_structured", new=AsyncMock(return_value={"result": "模拟案例"})))
                qcc_cases = stack.enter_context(patch.object(ask_company_evidence, "search_qcc_mcp_cases", new=AsyncMock(return_value="")))
                main.init_db()
                result = await main.ask_question(question="检索建设工程相关案例", source_mode="hybrid", case_search=True, memory_enabled=False)
                cases.assert_awaited_once()
                self.assertEqual(cases.await_args.kwargs["sources"], sources)
                self.assertEqual([source["name"] for source in result["external_sources"]], labels)
                qcc_cases.assert_not_awaited()

    async def test_legacy_manual_source_alias_obeys_strategy(self):
        with patch.object(main, "ai_strategy_snapshot", return_value=ask_with_strategy(["aluris"])):
            with self.assertRaises(HTTPException) as caught:
                await main.ask_question.__wrapped__(question="检索相关案例", model="fixture", source_mode="mcp_both", request_id=None)
        self.assertEqual(caught.exception.status_code, 400)
        self.assertIn("national_law", caught.exception.detail)

    async def test_local_article_summary_selects_no_mcp(self):
        with patch.object(
            main,
            "_call_ai_with_fallback",
            new=AsyncMock(return_value=(ai_json({"sources": [], "reason": "本地文章总结"}), "model")),
        ):
            selected = await main._plan_auto_mcp_sources("总结当前打开的文章")
        self.assertEqual(selected, set())

    def test_opencode_deepseek_v4_uses_bounded_report_timeout(self):
        self.assertEqual(main._get_timeout("opencode:deepseek-flash"), 180.0)
        self.assertEqual(main._get_timeout("opencode:deepseek-v4-pro"), 120.0)


if __name__ == "__main__":
    unittest.main()
