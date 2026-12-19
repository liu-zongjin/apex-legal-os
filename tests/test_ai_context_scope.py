"""Anonymous selection controls for AI Enhance and its case-hub entry."""
import json
import unittest

from backend.ai_context_scope import allow_case_background, no_history, request_scope, same_selection


def files(*paths):
    return {'type': 'case_files', 'caseId': 1, 'paths': list(paths)}


def combined(selection):
    return {'type': 'combined', 'kinds': ['knowledge', 'files'], 'caseHub': True, 'files': selection}


def attachments(session, *ids):
    return {'type': 'local_attachments', 'sessionId': session, 'files': [{'id': i} for i in ids]}


class BackgroundScopeTests(unittest.TestCase):
    def test_comparison_labels_are_outside_the_source_and_do_not_change_the_question(self):
        from backend import case_files, ask_combined
        from backend.ai_context_scope import comparison_scope
        q = '上次的交货记录与本轮提供的单据一致吗？'
        sentence = '仓库核对单载明六月有两次交货。'
        rows = [dict(relative_path='核对单.txt', display_name='核对单', locator='正文', chunk_text=sentence)]
        for messages in [case_files._file_question_messages(q,rows,rows,False,''),
                         ask_combined.build_messages(q, [dict(kind='files', block=sentence)])]:
            prompt = messages[1]['content']
            self.assertIn('本轮提供的单据', prompt.split(sentence)[0])
            self.assertEqual(prompt.count(q), 1)
            self.assertEqual(prompt.count(sentence), 1)
            self.assertLess(prompt.index('本轮对照范围'), prompt.index(sentence))
        self.assertFalse(comparison_scope('本次材料的付款期限是什么？'))
        self.assertFalse(comparison_scope('上次说的另一个案子有什么进展？'))
        self.assertNotIn('本轮对照范围', ask_combined.build_messages(q, [dict(kind='knowledge', block=sentence)])[1]['content'])

    def allowed(self, current, source, question='付款日期是哪天？', content='付款日期更正为三月八日'):
        return allow_case_background(current, source, question, content)

    def test_current_request_overrides_stored_selection_in_each_route(self):
        a = files('甲合同.txt')
        b = files('乙合同.txt')
        for saved in (a, combined(a), None):
            for requested in (b['paths'], json.dumps(b['paths'])):
                with self.subTest(saved=saved, requested=requested):
                    current = request_scope(saved, paths=requested)
                    self.assertFalse(self.allowed(current, a))
                    self.assertTrue(self.allowed(current, combined(b)))
        self.assertEqual(a, files('甲合同.txt'))
        self.assertEqual(request_scope(combined(a)), combined(a))

    def test_selection_identity_uses_materials_not_ui_properties(self):
        saved = combined({**files('附件/', '合同.pdf'), 'caseTitle': '匿名案件', 'files': [{'name': '合同.pdf'}]})
        self.assertTrue(same_selection(request_scope(saved, paths=['合同.pdf', '附件/']), saved))
        self.assertTrue(same_selection(files('合同.pdf', '附件/'), saved))
        self.assertFalse(same_selection(files('附件/合同.pdf'), saved))
        self.assertFalse(same_selection({**files('附件/', '合同.pdf'), 'caseId': 2}, saved))
        self.assertFalse(same_selection(files(), files()))
        self.assertFalse(same_selection(saved, None))
        self.assertTrue(same_selection(None, {'type': 'direct_ai'}))
        upload = attachments('s1', 'a', 'b')
        upload['files'][0]['name'] = '同名文件.pdf'
        self.assertTrue(same_selection(request_scope(upload, session_id='s1', file_ids=['b', 'a']), upload))
        self.assertFalse(same_selection(attachments('s1', 'a'), upload))
        self.assertFalse(same_selection(attachments('s2', 'a', 'b'), upload))

    def test_all_source_paths_must_fit_the_current_files_or_subtrees(self):
        current = combined(files('附件/甲/', '补充协议.pdf'))
        self.assertTrue(self.allowed(current, files('补充协议.pdf', '附件/甲/子目录/流水.pdf')))
        self.assertTrue(self.allowed(current, files('附件/甲/子目录/')))
        for source in (None, files('附件/甲乙/流水.pdf'), files('附件/'), files('__CASE_ROOT__'),
                       files('附件/甲/流水.pdf', '附件/乙/流水.pdf'), files('附件/甲/../乙/流水.pdf'),
                       files('附件/甲/流水.pdf', None), {'type': 'case_database', 'caseId': 1}):
            with self.subTest(source=source):
                self.assertFalse(self.allowed(current, source))
        self.assertFalse(self.allowed(files('附件/甲'), files('附件/甲/流水.pdf')))

    def test_malformed_scope_never_restores_a_broader_saved_selection(self):
        previous = files('__CASE_ROOT__')
        for value in ('', 'not-json', '[]', '{}', '["__CASE_ROOT__", "a.txt"]', '[""]', [None]):
            with self.subTest(value=value):
                self.assertFalse(self.allowed(request_scope(previous, paths=value), files('a.txt')))
        self.assertFalse(self.allowed(combined(None), files('a.txt')))

    def test_upload_sessions_and_per_file_selection_are_isolated(self):
        saved = attachments('s1', 'a', 'b')
        current = request_scope(combined(saved), session_id='s1', file_ids='["b"]')
        self.assertTrue(self.allowed(current, attachments('s1', 'b')))
        self.assertFalse(self.allowed(current, attachments('s2', 'b')))
        self.assertFalse(self.allowed(current, saved))
        self.assertFalse(self.allowed(current, None))
        self.assertFalse(self.allowed(None, combined(saved)))
        self.assertFalse(self.allowed(files('__CASE_ROOT__'), saved))
        self.assertEqual(saved, attachments('s1', 'a', 'b'))

    def test_only_specified_materials_even_when_the_paths_match(self):
        source = files('合同.pdf')
        for question in ('仅依据所选文件核对付款日期。', '沿用上次格式，只根据今天上传的文件核对。',
                         '仅以《合同》为准', '只查看合同.pdf', '仅限本次材料', '不要参考历史对话'):
            with self.subTest(question=question):
                self.assertFalse(self.allowed(source, source, question))
        self.assertTrue(self.allowed(source, source, '结合此前更正，只需回答日期'))
        for request in ('不要使用历史', '不要使用记忆', '请勿参考之前的对话', '不参考聊天记录'):
            with self.subTest(request=request):
                self.assertTrue(no_history(request))
        self.assertFalse(no_history('沿用上次格式，只根据今天上传的文件核对'))

    def test_same_case_different_obligation_does_not_enter_the_background(self):
        current = files('__CASE_ROOT__')
        for question, content in (('乙合同付款日？', '甲合同付款日是三月八日。'),
                                  ('核对乙合同', '甲合同和乙合同的价款分别是三万和四万'),
                                  ('合同编号 HT01 的付款', '合同编号 HT02 的付款已到账'),
                                  ('甲合同第2期款项', '甲合同第一期的付款已到账')):
            with self.subTest(content=content):
                self.assertFalse(self.allowed(current, current, question, content))
        self.assertFalse(self.allowed(current, files('甲合同.pdf'), '乙合同付款日？'))
        self.assertTrue(self.allowed(current, current, '甲合同第2期款项', '甲合同第二期的付款已到账'))
        self.assertTrue(self.allowed(current, current, '比较甲合同和乙合同价款', '甲合同价款三万元'))
        self.assertTrue(self.allowed(current, files('甲合同.pdf', '乙合同.pdf'), '核对甲合同付款日', '甲合同三月付款'))
        self.assertTrue(self.allowed(current, files('合同编号HT01.pdf'), '核对合同编号HT01的付款日'))
        self.assertTrue(self.allowed(current, None))
        self.assertTrue(self.allowed({'type': 'case_database', 'caseId': 1}, files('甲合同.pdf')))
