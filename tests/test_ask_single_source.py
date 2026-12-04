"""Characterize single-source answers without contacting external services."""

import unittest
from unittest.mock import AsyncMock, patch

from backend import ai_context, main, qq_mail_mcp, quark_drive_mcp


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
        provider.assert_awaited_once_with('查找材料')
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
