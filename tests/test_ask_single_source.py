"""Characterize single-source answers without contacting external services."""

import json
import unittest
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import ai_context, main, qq_mail_mcp, quark_drive_mcp
from backend.ai_strategy import DEFAULT_STRATEGY
from backend.ask_stream import register_ask_stream


class DriveAskFormTests(unittest.TestCase):
    file = {"fid": "~token|File", "name": "甲.pdf", "is_folder": False}
    directory = {"fid": "~token|file", "name": "乙", "is_folder": True}

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.temp = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch.object(main, "DB_PATH", self.temp / "anonymous.db"))
        main.init_db()
        self.strategy = {"id": 1, "version_label": "匿名", "config": deepcopy(DEFAULT_STRATEGY)}
        stack.enter_context(patch.object(main, "ai_strategy_snapshot", return_value=self.strategy))
        stack.enter_context(patch.object(ai_context, "CALL_AI", None))
        self.records = {}
        self.enabled = stack.enter_context(patch.object(main, "platform_enabled", return_value=True))
        self.model_calls = [
            stack.enter_context(patch.object(main, key, new=AsyncMock(side_effect=AssertionError(key))))
            for key in ("_plan_ask_intent", "_call_ai_with_fallback", "_resolve_follow_up_question", "_ask_direct_ai")
        ]
        stack.enter_context(patch.object(quark_drive_mcp, "configured_scopes", side_effect=AssertionError("global scope")))
        self.answer = [{"type": "result", "data": {"text_block": {"text": "匿名回答"}}}]
        self.run = stack.enter_context(patch.object(quark_drive_mcp, "_run_cli", new=AsyncMock(return_value=self.answer)))
        app = FastAPI()
        app.post("/api/ask")(main.ask_question)
        register_ask_stream(app, main.ask_question)
        self.client = stack.enter_context(TestClient(app))

    def post(self, items, source="mcp:quark_drive", history=None, saved_items=None):
        data = {
            "question": "请查一下它的金额", "source_mode": source, "memory_enabled": "false",
            "quark_items": items if isinstance(items, str) else json.dumps(items),
            "conversation_context": json.dumps([{"role": "user", "content": "上一轮的内容"}]),
        }
        if history:
            key = "ask_history_" + history
            records = self.records.setdefault(key, [])
            mid = f"{key}-{len(records)}"
            records.append({"id": mid, "role": "user", "content": data["question"],
                            "ts": 1700000000000 + len(records), "contextEligible": True})
            selection = items if saved_items is None else saved_items
            main.save_ai_ask_history(main.AIAskHistoryPayload(
                history_key=key, context={"quarkScope": {"sourceMode": source, "items": selection}},
                records=records,
            ))
            data.update(history_key=key, current_message_id=mid)
        return self.client.post("/api/ask", data=data)

    def test_isolated_file_and_folder_scopes_bypass_generic_models(self):
        mixed = [self.file, self.directory, dict(self.file, fid="~rotated|File")]
        first = self.post(mixed, history="test-a")
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["quark_drive_scope_folders"], 1)
        self.assertEqual(first.json()["quark_drive_scope_files"], 1)
        self.assertEqual(first.json()["quark_drive_scope_names"], ["甲.pdf", "乙"])
        self.assertIn("甲.pdf、乙", first.json()["research_trace"][0])
        other = self.post([self.directory], history="test-b")
        self.assertEqual(other.json()["quark_drive_scope_names"], ["乙"])
        restored = self.post(mixed, history="test-a")
        self.assertEqual(restored.json()["quark_drive_scope_names"], ["甲.pdf", "乙"])
        self.assertEqual([call.args for call in self.run.await_args_list], [
            ("qa", "--query", "请查一下它的金额", "--fid-list", ids)
            for ids in ("~token|File,~token|file", "~token|file", "~token|File,~token|file")
        ])
        for provider in self.model_calls:
            provider.assert_not_awaited()

    def test_stale_scope_does_not_retrieve_files_from_another_saved_chat(self):
        for scope in ([], [self.directory]):
            with self.subTest(scope=scope):
                result = self.post(scope, history="saved", saved_items=[self.file])
                self.assertEqual(result.status_code, 409, result.text)
        self.run.assert_not_awaited()

    def test_removed_scope_searches_only_for_the_current_question(self):
        path = self.temp / "items.jsonl"
        path.write_text('{"fid":"~new|result"}', encoding="utf-8")
        self.run.side_effect = [[
            {"type": "result", "data": {"total": 1}},
            {"type": "artifact", "data": {"file_path": str(path)}},
        ], self.answer]
        result = self.post([], history="test-clear")
        self.assertEqual(result.json()["quark_drive_scope_names"], [])
        self.assertEqual(self.run.await_args_list[0].args[0], "search")
        self.assertEqual(self.run.await_args_list[1].args[-1], "~new|result")

    def test_invalid_or_disallowed_scope_never_invokes_any_provider(self):
        for wrong in ("", "[", "null", "{}", [None], [self.file, {}], [dict(self.file, fid="0")],
                      [dict(self.file, fid="a,b")], [dict(self.file, name="")],
                      [dict(self.file, is_folder="false")], [self.file] * 101):
            with self.subTest(wrong=str(wrong)[:50]):
                self.assertEqual(self.post(wrong).status_code, 400)
        for mode in ("hybrid", "local_only", "direct_ai", "mcp:qq_mail", "mcp:quark_drive,unknown"):
            self.assertEqual(self.post([self.file], source=mode).status_code, 400)
        self.assertEqual(self.client.post("/api/ask", data={
            "source_mode": "mcp:quark_drive", "question": "重复", "quark_items": ["[]", "[]"],
        }).status_code, 400)
        self.assertEqual(self.client.post("/api/ask-stream", data={
            "source_mode": "direct_ai", "question": "重复", "quark_items": "[]",
        }).status_code, 400)
        self.enabled.return_value = False
        self.assertEqual(self.post([self.file]).status_code, 400)
        self.enabled.return_value = True
        self.strategy["config"]["routing"]["allowed_sources"].remove("quark_drive")
        self.assertEqual(self.post([self.file]).status_code, 400)
        self.run.assert_not_awaited()
        for provider in self.model_calls:
            provider.assert_not_awaited()

    def test_multi_source_uses_full_fid_and_original_question_for_drive(self):
        with patch.object(main, "_plan_ask_intent", new=AsyncMock(return_value={"status": "skipped"})), \
             patch.object(main, "_resolve_follow_up_question", new=AsyncMock(return_value="补全后的问题")), \
             patch.object(qq_mail_mcp, "answer_from_mail", new=AsyncMock(return_value={"answer": "匿名邮件"})) as mail, \
             patch.object(main, "_call_ai_answer_with_continuation", new=AsyncMock(return_value=("合并回答", None, "fixture"))):
            result = self.post([self.file], source="mcp:qq_mail,quark_drive", history="mixed")
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["quark_drive_scope_names"], ["甲.pdf"])
        self.assertEqual(result.json()["quark_drive_scope_files"], 1)
        self.assertIn("甲.pdf", "".join(result.json()["research_trace"]))
        self.assertEqual(self.run.await_args.args, ("qa", "--query", "请查一下它的金额", "--fid-list", "~token|File"))
        mail.assert_awaited_once()


class SingleSourceAskTests(unittest.IsolatedAsyncioTestCase):
    async def ask(self, source, request_id):
        with patch.object(main, '_get_kb_meta', side_effect=AssertionError('local article catalog accessed')):
            return await main.ask_question(
                question='查找材料', model='deepseek-flash', source_mode='mcp:' + source,
                request_id=request_id, memory_enabled=False,
            )

    async def test_drive_result_preserves_scope_and_completion(self):
        provider = AsyncMock(return_value={
            'answer': '匿名网盘结果', 'matched_files': 3,
            'scope_folders': 2, 'scope_names': ['匿名目录'],
        })
        with patch.object(main, 'platform_enabled', return_value=True), \
             patch.object(main, '_call_ai_with_fallback', new=AsyncMock(side_effect=AssertionError('unexpected model call'))), \
             patch.object(ai_context, 'CALL_AI', None), \
             patch.object(quark_drive_mcp, 'answer_from_drive', new=provider):
            result = await self.ask('quark_drive', 'fixture_drive_result')
        provider.assert_awaited_once_with('查找材料', items=None)
        self.assertEqual(result['answer'], '匿名网盘结果')
        self.assertTrue(result['quark_drive_used'])
        self.assertEqual((result['quark_drive_matched_files'], result['quark_drive_scope_folders']), (3, 2))
        self.assertEqual(result['quark_drive_scope_names'], ['匿名目录'])
        self.assertEqual(result['sources'], [])
        self.assertEqual(main.get_ask_progress('fixture_drive_result')['status'], 'complete')

    async def test_drive_recoverable_error_remains_a_result(self):
        provider = AsyncMock(side_effect=quark_drive_mcp.QuarkDriveMCPError('请在24小时后重试'))
        with patch.object(main, 'platform_enabled', return_value=True), \
             patch.object(ai_context, 'CALL_AI', None), \
             patch.object(quark_drive_mcp, 'answer_from_drive', new=provider):
            result = await self.ask('quark_drive', 'fixture_drive_pending')
        self.assertFalse(result['quark_drive_used'])
        self.assertEqual(result['answer'], '请在24小时后重试')
        self.assertIn('索引', result['research_trace'][0])
        self.assertEqual(main.get_ask_progress('fixture_drive_pending')['status'], 'complete')

    async def test_all_mail_accounts_preserve_source_and_tool_details(self):
        for account in ('qq_mail', 'qq_exmail', 'netease_exmail'):
            with self.subTest(account=account):
                provider = AsyncMock(return_value={'answer': '匿名邮件结果', 'executed_tools': ['search_mail']})
                with patch.object(main, '_call_ai_with_fallback', new=AsyncMock(side_effect=AssertionError('unexpected model call'))), \
                     patch.object(ai_context, 'CALL_AI', None), \
                     patch.object(qq_mail_mcp, 'answer_from_mail', new=provider):
                    result = await self.ask(account, 'fixture_mail_' + account)
                provider.assert_awaited_once_with('查找材料', account=account)
                self.assertTrue(result[account + '_used'])
                self.assertEqual(result[account + '_executed_tools'], ['search_mail'])
                self.assertEqual(result['external_sources'][0]['url'], qq_mail_mcp.MAILBOX_CONFIGS[account]['portal_url'])
                self.assertEqual(result['sources'], [])
                self.assertEqual(main.get_ask_progress('fixture_mail_' + account)['status'], 'complete')

    async def test_mail_error_remains_a_source_scoped_result(self):
        provider = AsyncMock(side_effect=qq_mail_mcp.QQMailMCPError('匿名邮箱不可用'))
        with patch.object(ai_context, 'CALL_AI', None), \
             patch.object(qq_mail_mcp, 'answer_from_mail', new=provider):
            result = await self.ask('qq_mail', 'fixture_mail_error')
        self.assertEqual(result['answer'], '匿名邮箱不可用')
        self.assertFalse(result['qq_mail_used'])
        self.assertEqual(result['qq_mail_error'], '匿名邮箱不可用')
        self.assertEqual(main.get_ask_progress('fixture_mail_error')['status'], 'complete')
