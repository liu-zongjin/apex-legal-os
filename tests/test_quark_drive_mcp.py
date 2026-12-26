import json
import copy
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import mcp_manager, quark_drive_mcp
from backend.ai_strategy import DEFAULT_STRATEGY, validate_config


def search_fixture(folder, items):
    path = Path(folder) / "results.jsonl"
    path.write_text("\n".join(json.dumps(item) for item in items), encoding="utf-8")
    return [
        {"type": "result", "data": {"file_list": items[:1], "total": len(items)}},
        {"type": "artifact", "data": {"file_path": str(path)}},
    ]


class QuarkFolderScopeTests(unittest.TestCase):
    route = "/api/quark-drive/folder-scopes"

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {quark_drive_mcp.FOLDER_SCOPES_ENV: "[]"}))
        stack.enter_context(patch.object(mcp_manager, "_write_local_settings", side_effect=os.environ.update))
        stack.enter_context(patch.object(mcp_manager, "_reload_runtime"))
        app = FastAPI()
        mcp_manager.register_mcp_manager_routes(app, lambda request: None)
        self.client = stack.enter_context(TestClient(app))

    def test_save_search_result_preserves_full_fid_and_first_selection(self):
        folder = {"fid": "~1_a-B|Folder_01", "name": "匿名资料"}
        other = {"fid": "~1_a-B|folder_01", "name": "匿名资料"}
        legacy = {"fid": "~1_TgTYs6P5CoQ1WzCYY-d6ZrK_yoOOX9JgFE", "name": "旧目录"}
        repeat = dict(folder, fid="~2_rotated|Folder_01")
        with tempfile.TemporaryDirectory() as temp:
            rows = search_fixture(temp, [
                {"fid": item["fid"], "filename": item["name"], "category": 0, "full_path": [{"name": "项目"}]}
                for item in [folder, repeat, other]
            ])
            with patch.object(quark_drive_mcp, "_run_cli", new=AsyncMock(return_value=rows)) as run:
                result = self.client.post("/api/quark-drive/folders/search", json={
                    "keyword": "资料", "category": 0, "parent_fid": "~token|project",
                })
        args = run.await_args.args
        self.assertEqual(args[0], "search")
        self.assertEqual(args[args.index("--search-type") + 1], "dir")
        self.assertEqual(args[args.index("--parent-fid") + 1], "~token|project")
        self.assertEqual(result.json()["total_matched"], 2)
        self.assertFalse(result.json()["truncated"])
        selected = result.json()["folders"][0]
        self.assertEqual(selected["location"], "项目")
        response = self.client.put(self.route, json={"folders": [selected, repeat, other, legacy]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["folders"], [folder, other, legacy])
        self.assertEqual(self.client.get(self.route).json()["folders"], [folder, other, legacy])

    def test_invalid_fid_cannot_replace_or_clear_saved_scope(self):
        folder = {"fid": "folder-1", "name": "资料"}
        self.client.put(self.route, json={"folders": [folder]}).raise_for_status()
        for fid in ("", "0", "--all", "|tail", "head|", "a||b", "a,b", "~a|b,c", "a b", "a\nb", "a" * 201):
            with self.subTest(fid=fid):
                response = self.client.put(self.route, json={"folders": [dict(folder, fid=fid)]})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(self.client.get(self.route).json()["folders"], [folder])
        self.assertEqual(self.client.put(self.route, json={"folders": []}).json()["folders"], [])

    def test_picker_marks_truncation_and_never_guesses_from_preview(self):
        with tempfile.TemporaryDirectory() as temp:
            rows = search_fixture(temp, [
                {"fid": f"~1|file{i}", "filename": "文件.pdf", "category": 4} for i in range(101)
            ])
            with patch.object(quark_drive_mcp, "_run_cli", new=AsyncMock(side_effect=[rows, rows[:1]])) as run:
                route = "/api/quark-drive/folders/search"
                response = self.client.post(route, json={"keyword": "文件", "category": None})
                preview = self.client.post(route, json={"keyword": "文件"})
        self.assertNotIn("--search-type", run.await_args_list[0].args)
        self.assertEqual(response.json()["total_matched"], 101)
        self.assertTrue(response.json()["truncated"])
        self.assertEqual(len(response.json()["folders"]), 100)
        self.assertFalse(response.json()["folders"][0]["is_folder"])
        self.assertEqual(preview.status_code, 502)


class QuarkDriveMCPTests(unittest.IsolatedAsyncioTestCase):
    def test_manager_exposes_quark_as_local_mcp_adapter(self):
        server = mcp_manager._definition("quark_drive")
        self.assertEqual(server["protocol"], "quark_skill")
        self.assertIn("文件知识问答", server["tools"])

    def test_v1_strategy_migrates_source_once_and_v2_respects_disable(self):
        old = copy.deepcopy(DEFAULT_STRATEGY)
        old["schema_version"] = 1
        old["routing"]["allowed_sources"].remove("quark_drive")
        migrated = validate_config(old)["normalized_config"]
        self.assertIn("quark_drive", migrated["routing"]["allowed_sources"])

        current = copy.deepcopy(migrated)
        current["routing"]["allowed_sources"].remove("quark_drive")
        preserved = validate_config(current)["normalized_config"]
        self.assertNotIn("quark_drive", preserved["routing"]["allowed_sources"])

    def test_search_keyword_is_bounded_and_keeps_topic(self):
        question = "请根据夸克网盘中的内容，建设工程价款优先受偿权在破产程序中如何行使？" * 2
        keyword = quark_drive_mcp._search_keyword(question)
        self.assertLessEqual(len(keyword), 50)
        self.assertIn("建设工程价款优先受偿权", keyword)

    def test_artifact_fids_are_deduplicated(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "results.jsonl"
            path.write_text(
                "\n".join([
                    json.dumps({"fid": "a", "filename": "A.pdf"}),
                    json.dumps({"data": {"file_list": [{"fid": "b"}, {"fid": "a"}]}}),
                ]),
                encoding="utf-8",
            )
            self.assertEqual(quark_drive_mcp._read_artifact_fids(path), ["a", "b"])

    def test_configured_scopes_are_sanitized_and_deduplicated(self):
        value = json.dumps([
            {"fid": "folder-1", "name": "项目资料"},
            {"fid": "folder-1", "name": "重复项"},
            {"fid": "~first|ABC", "name": "附录"},
            {"fid": "~later|ABC", "name": "重复的附录"},
            {"fid": "", "name": "无效项"},
        ])
        with patch.dict(os.environ, {quark_drive_mcp.FOLDER_SCOPES_ENV: value}):
            self.assertEqual(
                quark_drive_mcp.configured_scopes(),
                [{"fid": "folder-1", "name": "项目资料"}, {"fid": "~first|ABC", "name": "附录"}],
            )

    async def test_browse_matches_rotated_parent_and_path_but_not_same_name(self):
        items = [
            {"fid": "~now|doc", "filename": "附件", "category": 4, "path": "0,~path|Root"},
            {"fid": "~now|child", "filename": "资料", "parent_fid": "~parent|Root"},
            {"fid": "~later|child", "filename": "资料", "parent_fid": "~later|Root"},
        ]
        paths = []

        async def browse(*args, **kwargs):
            self.assertEqual(args[:4], ("browse", "--parent-fid", "~old|Root", "--all"))
            path = Path(args[args.index("--task-dir") + 1]) / "browse.jsonl"
            paths.append(path)
            path.write_text("\n".join(json.dumps(item) for item in items), encoding="utf-8")
            return [{"type": "result", "data": {"file_path": str(path), "count": len(items), "hasMore": False}}]

        with patch.object(quark_drive_mcp, "_run_cli", side_effect=browse) as run:
            result = await quark_drive_mcp.browse_folder("~old|Root", "资料")
        run.assert_awaited_once()
        self.assertFalse(paths[0].exists())
        self.assertTrue(result["folder_seen"])
        self.assertEqual([item["fid"] for item in result["items"]], ["~now|child", "~now|doc"])
        self.assertEqual([item["location"] for item in result["items"]], ["资料", "资料"])

    async def test_browse_root_uses_artifact_and_rejects_incomplete_response(self):
        with tempfile.TemporaryDirectory() as temp:
            rows = search_fixture(temp, [{"fid": "f1", "filename": "文件", "category": 4}])
            incomplete = [{"type": "result", "data": {"hasMore": True}}]
            with patch.object(quark_drive_mcp, "_run_cli", new=AsyncMock(side_effect=[rows, incomplete])) as run:
                result = await quark_drive_mcp.browse_folder("0")
                with self.assertRaisesRegex(quark_drive_mcp.QuarkDriveMCPError, "未读取完整"):
                    await quark_drive_mcp.browse_folder("0")
        self.assertEqual(run.await_args.args[:4], ("browse", "--parent-fid", "0", "--all"))
        self.assertEqual(result["items"][0]["name"], "文件")

    def test_usage_status_tracks_local_calls_without_claiming_official_balance(self):
        with tempfile.TemporaryDirectory() as folder:
            usage_path = Path(folder) / "usage.json"
            with patch.object(quark_drive_mcp, "_USAGE_PATH", usage_path):
                quark_drive_mcp._record_usage("search", True, "成功")
                quark_drive_mcp._record_usage("qa", False, "文件仍在分析")
                usage = quark_drive_mcp.usage_status()
        self.assertEqual(usage["search_count"], 1)
        self.assertEqual(usage["assistant_count"], 1)
        self.assertEqual(usage["assistant_success_count"], 0)
        self.assertFalse(usage["official_remaining_available"])
        self.assertEqual(usage["max_files_per_question"], 10_000)

    async def test_answer_searches_once_then_asks_with_same_session(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "results.jsonl"
            path.write_text(json.dumps({"fid": "file-1"}), encoding="utf-8")
            search_rows = [
                {"code": 0, "type": "result", "data": {"total": 1}},
                {"code": 0, "type": "artifact", "data": {"file_path": str(path)}},
            ]
            answer_rows = [{
                "code": 0,
                "type": "result",
                "data": {"text_block": {"title": "RAG答案", "text": "依据网盘文件作答。"}},
            }]
            with patch.dict(os.environ, {quark_drive_mcp.FOLDER_SCOPES_ENV: '[{"fid":"old","name":"旧范围"}]'}):
                with patch.object(
                    quark_drive_mcp,
                    "_run_cli",
                    new=AsyncMock(side_effect=[search_rows, answer_rows]),
                ) as run:
                    result = await quark_drive_mcp.answer_from_drive("文件中约定的付款期限是什么？", items=[])

        self.assertEqual(result["answer"], "依据网盘文件作答。")
        self.assertEqual(run.await_count, 2)
        first, second = run.await_args_list
        self.assertEqual(first.args[0], "search")
        self.assertEqual(second.args[0], "qa")
        self.assertFalse(second.kwargs["check_update"])
        self.assertEqual(second.args[second.args.index("--fid-list") + 1], "file-1")
        self.assertEqual(first.kwargs["session_id"], second.kwargs["session_id"])

    async def test_excessive_or_invalid_search_scope_never_reaches_qa(self):
        with tempfile.TemporaryDirectory() as temp:
            for items in ([{"fid": f"f{i}"} for i in range(101)], [{"fid": "a,b"}], [{"fid": "0"}]):
                rows = search_fixture(temp, items)
                with patch.object(quark_drive_mcp, "_run_cli", new=AsyncMock(return_value=rows)) as run:
                    with self.assertRaises(quark_drive_mcp.QuarkDriveMCPError):
                        await quark_drive_mcp.answer_from_drive("匿名文件", items=[])
                run.assert_awaited_once()

    async def test_scoped_answer_asks_selected_folders_without_whole_drive_search(self):
        scopes = json.dumps([
            {"fid": "~token|folder-a", "name": "A项目"},
            {"fid": "folder-b", "name": "B项目"},
        ])
        answer_rows = [{
            "code": 0,
            "type": "result",
            "data": {"text_block": {"title": "限定范围", "text": "只依据两个项目文件夹。"}},
        }]
        with patch.dict(os.environ, {quark_drive_mcp.FOLDER_SCOPES_ENV: scopes}):
            with patch.object(
                quark_drive_mcp, "_run_cli", new=AsyncMock(return_value=answer_rows)
            ) as run:
                result = await quark_drive_mcp.answer_from_drive("合同约定是什么？")

        self.assertEqual(run.await_count, 1)
        self.assertEqual(run.await_args_list[0].args[0], "qa")
        self.assertIn("~token|folder-a,folder-b", run.await_args_list[0].args)
        self.assertEqual(result["scope_folders"], 2)
        self.assertEqual(result["matched_files"], 0)

    async def test_scoped_answer_returns_provider_analysis_status(self):
        scopes = json.dumps([{"fid": "folder-a", "name": "A项目"}])
        with patch.dict(os.environ, {quark_drive_mcp.FOLDER_SCOPES_ENV: scopes}):
            with patch.object(
                quark_drive_mcp,
                "_run_cli",
                new=AsyncMock(side_effect=quark_drive_mcp.QuarkDriveMCPError("请在24小时后重试")),
            ) as run:
                with self.assertRaisesRegex(quark_drive_mcp.QuarkDriveMCPError, "24小时"):
                    await quark_drive_mcp.answer_from_drive("合同约定是什么？")

        self.assertEqual(run.await_count, 1)

    async def test_damaged_legacy_configuration_does_not_allow_whole_drive_search(self):
        for scopes in ("[", "null", '[{"fid":"0","name":"根目录"}]', '[{"fid":"x,y","name":"无效"}]'):
            with patch.dict(os.environ, {quark_drive_mcp.FOLDER_SCOPES_ENV: scopes}), \
                 patch.object(quark_drive_mcp, "_run_cli", new=AsyncMock()) as run:
                with self.assertRaisesRegex(quark_drive_mcp.QuarkDriveMCPError, "范围无效"):
                    await quark_drive_mcp.answer_from_drive("这份材料是什么")
                run.assert_not_awaited()

    async def test_direct_adapter_rejects_corrupt_explicit_selection_without_searching(self):
        with patch.object(quark_drive_mcp, "_run_cli", new=AsyncMock()) as run:
            for items in ([{"fid": "0", "name": "云盘", "is_folder": True}], [{}], ["a,b"], {}):
                with self.assertRaises(quark_drive_mcp.QuarkDriveMCPError):
                    await quark_drive_mcp.answer_from_drive("查询", items=items)
            run.assert_not_awaited()

    async def test_empty_search_does_not_retry_or_ask(self):
        rows = [{"code": 0, "type": "result", "data": {"total": 0}}]
        with patch.dict(os.environ, {quark_drive_mcp.FOLDER_SCOPES_ENV: ""}):
            with patch.object(quark_drive_mcp, "_run_cli", new=AsyncMock(return_value=rows)) as run:
                with self.assertRaisesRegex(quark_drive_mcp.QuarkDriveMCPError, "未在夸克网盘"):
                    await quark_drive_mcp.answer_from_drive("不存在的材料")
        self.assertEqual(run.await_count, 1)


if __name__ == "__main__":
    unittest.main()
