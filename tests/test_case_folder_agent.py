"""End-to-end anonymous folder Q&A with provider calls intercepted."""
import asyncio
import importlib.util
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import fitz
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import case_files, main
from backend.case_automation import bind_case_folder, ensure_case_automation_schema, get_case_folder_names


class FolderAsk(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / 'case'
        self.root.mkdir()
        db = patch.object(main, 'DB_PATH', self.base/'test.db')
        db.start()
        self.addCleanup(db.stop)
        main.init_db()
        with main.get_db() as conn:
            conn.execute("INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES(701,'匿名案件','2026-01-01','2026-01-01')")
        ensure_case_automation_schema(main.get_db)
        bind_case_folder(main.get_db, 701, str(self.root), self.root, self.root.stat())
        self.call = AsyncMock(return_value=('原文见 [FILE:1]。', '', 'deepseek-flash'))
        self.planner = AsyncMock(return_value=('{"calls":[]}', '', 'deepseek-flash'))
        self.parser = Mock(wraps=main._parse_case_local_file)
        app = FastAPI()
        case_files.register_case_file_routes(app, main.get_db, self.root, parse_file=self.parser, call_ai=self.call,
            folder_planner=self.planner, plan_intent=AsyncMock(return_value={'status':'skipped'}))
        app.post('/api/ask-combined')(main.ask_combined_sources)
        app.post('/api/case-hub/knowledge-pack')(main.export_case_hub_knowledge_pack)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.url = '/api/case-manager/cases/701/local-files/'
        self.form = dict(question='租赁合同租金是多少？', model='deepseek-flash', paths='["__CASE_ROOT__"]',
                         memory_enabled='false')

    def ask(self, **options):
        result = self.client.post(self.url+'ask', data={**self.form, **options})
        self.assertEqual(result.status_code, 200, result.text[:500])
        return result.json()

    def combined_request(self, **options):
        with patch.object(main, '_plan_ask_intent', AsyncMock(return_value={'status':'skipped'})), \
             patch.object(main, '_search_ask_articles', return_value=([], {})), \
             patch.object(main, '_case_folder_plan', self.planner), \
             patch.object(main, '_parse_case_local_file', self.parser), \
             patch.object(main, '_call_ai_answer_with_continuation', self.call):
            return self.client.post('/api/ask-combined', data={
                **self.form, 'focus_case_id':701, 'sources':'files,knowledge', **options})

    def scan(self, relative, count, *, caption=''):
        path = self.root / relative
        path.parent.mkdir(exist_ok=True, parents=True)
        with fitz.open() as doc:
            pixels = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 20, 30), False)
            pixels.clear_with(230)
            for _ in range(count):
                page = doc.new_page()
                page.insert_image(page.rect, pixmap=pixels)
                if caption:
                    page.insert_text((10, 30), caption)
            doc.save(path)

    def test_direct_file_claims_preserve_citation_and_do_not_turn_an_allegation_into_a_finding(self):
        name, quote = '情况说明.txt', '原告诉称，甲已支付货款。'
        (self.root / name).write_text(quote, encoding='utf8')
        with patch.object(case_files, '_AI_ATTACHMENT_ROOT', self.base / 'sessions'):
            prepared = self.client.post('/api/ai-ask/local-files/prepare',
                                        files=[('files', (name, quote.encode(), 'text/plain'))])
            self.assertEqual(prepared.status_code, 200, prepared.text)
            for url, scope in (
                (self.url + 'ask', {'paths': '["__CASE_ROOT__"]'}),
                (self.url + 'ask', {'paths': json.dumps([name])}),
                ('/api/ai-ask/local-files/ask', {'session_id': prepared.json()['session_id']}),
            ):
                with self.subTest(scope=scope):
                    self.call.reset_mock()
                    self.call.return_value = ('法院查明甲已支付货款。[FILE:1]', '不可靠的推断', 'deepseek-flash')
                    result = self.client.post(url, data={**scope, 'model': 'deepseek-flash',
                        'memory_enabled': 'false', 'question': '甲的货款支付情况如何？'})
                    self.assertEqual(result.status_code, 200, result.text)
                    self.call.assert_awaited_once()
                    body = result.json()
                    self.assertNotIn('法院查明', body['answer'])
                    self.assertIn('待核实', body['answer'])
                    self.assertIn('当事人', body['answer'])
                    self.assertIn('[FILE:1]', body['answer'])
                    self.assertEqual(body['cited_sources'][0]['quote'], quote)
                    self.assertTrue(any('已撤回' in warning for warning in body['warnings']))
                    self.assertFalse(body['reasoning'])

    def test_claims_vs_final_ruling_reads_complaint_even_among_duplicate_judgments(self):
        complaint = '原告请求判令支付工程款及违约金共计八十万元。'
        trial = '一审判决支持工程款及违约金。'
        appeal = '撤销原判第二项，维持第一项工程款。'
        (self.root / '起诉状模板.txt').write_text('模板占位符', encoding='utf8')
        (self.root / '民事起诉状.txt').write_text(complaint, encoding='utf8')
        for n in range(40):
            (self.root / f'一审判决书{n}.txt').write_text(trial, encoding='utf8')
        (self.root / '二审判决书.txt').write_text(appeal, encoding='utf8')
        response = self.combined_request(sources='files', case_hub='true',
            question='本案原告诉请总额、构成与终审判付有何不同？指出被撤销的是哪一项。')
        self.assertEqual(response.status_code, 200, response.text[:200])
        prompt = str(self.call.await_args.args[1])
        for fact in (complaint, trial, appeal):
            self.assertIn(fact, prompt)
        self.assertNotIn('模板占位符', prompt)
        reading = response.json()['file_reading']
        self.assertEqual((reading['discovered'], reading['opened']), (43, 3))

    def test_claims_comparison_respects_subfolder_and_appeal_only_questions(self):
        (self.root / '起诉状.txt').write_text('原告主张工程款八十万元。', encoding='utf8')
        (self.root / '裁判').mkdir()
        (self.root / '裁判/二审判决书.txt').write_text('驳回上诉，维持原判。', encoding='utf8')
        for options in (dict(question='原告诉请与终审判付有什么区别？', paths='["裁判/"]'),
                        dict(question='二审判决如何处理上诉请求？')):
            with self.subTest(options=options):
                result = self.ask(**options)
                self.assertEqual(result['file_reading']['opened'], 1)
                prompt = str(self.call.await_args.args[1])
                self.assertIn('驳回上诉', prompt)
                self.assertNotIn('八十万元', prompt)

    def test_case_lookup_uses_statement_without_filename_in_both_entry_points(self):
        facts = '仓储人仍实际占有货物，双方就留置权的成立发生争议。'
        for index in range(120):
            (self.root / f'附件{index}.txt').write_text('其他材料', encoding='utf8')
        (self.root / '情况说明.txt').write_text(facts, encoding='utf8')
        outline = {'query': '仓储合同 实际占有 留置权', 'issues': [
            {'quote': facts, 'terms': ['实际占有', '留置权', '无此原文'],
             'reason': '留置权 合法占有', 'counter': '留置权 丧失占有'}]}
        self.call.return_value = ('所选原件【依据1】。', '', 'deepseek-flash')
        for hub in ('false', 'true'):
            with self.subTest(hub=hub), patch.object(main, '_call_ai_with_fallback', return_value=(
                    {'choices': [{'message': {'content': json.dumps(outline)}, 'finish_reason': 'stop'}]},
                    'deepseek-flash')) as prepare, patch('backend.case_research.search_cases_structured',
                                                        return_value={'cases': [], 'errors': []}) as search:
                response = self.combined_request(question='请结合本案材料检索支持原告观点的类案。',
                                                 sources='files,publicweb', case_hub=hub)
                self.assertEqual(response.status_code, 200, response.text[:200])
                reading = response.json()['file_reading']
                self.assertEqual((reading['discovered'], reading['opened']), (121, 1))
                self.assertEqual(reading['vision_pages'] + reading['ocr_pages'], 0)
                prepare.assert_awaited_once()
                self.assertIn(facts, prepare.await_args.args[1][-1]['content'])
                self.assertNotIn('情况说明.txt', prepare.await_args.args[1][-1]['content'])
                search.assert_awaited_once()
                self.assertEqual(search.await_args.args[0], outline['query'] + '\n检索目标：支持原告观点')
                self.assertEqual(search.await_args.kwargs['rank_issue_groups'], [('实际占有', '留置权')])
                self.assertEqual(len(search.await_args.kwargs['query_plan']['queries']), 3)

    def test_followup_scan_reaches_both_answers_and_cites_the_physical_page(self):
        self.scan('租赁合同.pdf', 14)
        fact = '租赁合同约定每月租金为1800元。'
        seen = []

        async def vision(items, *_):
            page = items[0]['visual_pages'][0] + 1
            seen.append(page)
            return [{'chunk_text': {1: '详见第三至六页。', 6: '见第十页。', 10: fact}.get(page, '续页')}]

        with patch('backend.ai_capabilities.resolve_image_input', AsyncMock(return_value=True)), \
             patch('backend.case_page_reader.scan_page_leads', return_value=([], 0)), \
             patch('backend.file_vision.read_visual_pages', vision):
            for combined in (False, True):
                with self.subTest(combined=combined):
                    seen.clear()
                    self.planner.side_effect = [
                        ('{"calls":[{"tool":"read","id":1,"pages":[3,4,5,6]}]}', '', 'deepseek-flash'),
                        ('{"calls":[{"tool":"read","id":1,"pages":[10]}]}', '', 'deepseek-flash'),
                        ('{"calls":[]}', '', 'deepseek-flash')]
                    cite = '【依据1】' if combined else '[FILE:7]'
                    self.call.return_value = (fact + cite, '', 'deepseek-flash')
                    result = self.combined_request().json() if combined else self.ask()
                    self.assertEqual(seen, [1, 2, 3, 4, 5, 6, 10])
                    self.assertEqual(result['file_reading']['vision_pages'], 7)
                    self.assertFalse(result['file_reading']['complete'])
                    self.assertIn(fact, self.call.await_args.args[1][1]['content'])
                    card = result['cited_sources'][0]
                    self.assertIn('第 10 页', card['locator'])
                    self.assertIn(fact, card['quote'])

    def test_issuance_date_reaches_both_prompts_despite_objections_and_a_misleading_filename(self):
        report = '鉴定报告征求意见稿_20250328.pdf'
        self.scan('原始材料/' + report, 45)
        self.scan('对鉴定征求意见稿的异议/4.pdf', 3)
        for index in range(42):
            (self.root / f'工程造价鉴定意见书征求意见稿异议{index}.txt').write_text(
                '附件4。' + '工程造价鉴定意见书征求意见稿的异议。' * 1100)
        question = '工程造价鉴定报告征求意见稿是什么时候出的？'
        seen = []

        async def vision(items, *_):
            page = items[0]['visual_pages'][0] + 1
            seen.append((items[0]['name'], page))
            return [{'chunk_text': {
                1: '法院通知，2025年3月25日收到鉴定报告。',
                2: '工程造价鉴定意见书征求意见函。附件4。',
                3: '反馈期限十五日。［无法辨认］',
                4: '工程造价鉴定意见书（征求意见稿）\n星河造价咨询中心\n2025 年 3 月 21 日',
            }.get(page, '附件表格')}]

        with patch('backend.ai_capabilities.resolve_image_input', AsyncMock(return_value=True)), \
             patch('backend.file_vision.read_visual_pages', vision):
            for combined in (False, True):
                with self.subTest(combined=combined):
                    seen.clear()
                    if combined:
                        self.call.return_value = ('封面日期见【依据1】。', '', 'deepseek-flash')
                        result = self.combined_request(question=question).json()
                        self.assertIn('第 4 页', result['cited_sources'][0]['locator'])
                    else:
                        result = self.ask(question=question)
                    self.assertIn((report, 4), seen)
                    self.assertLessEqual(len(seen), 5)
                    self.assertNotIn('4.pdf', [name for name, _ in seen])
                    self.assertIn('2025 年 3 月 21 日', self.planner.await_args.args[1][1]['content'])
                    self.assertIn('2025 年 3 月 21 日', self.call.await_args.args[1][1]['content'])
                    self.assertTrue(any('第 3 页' in msg for msg in result['warnings']))

    def test_long_native_signature_beats_repeated_titles_and_keeps_the_date_in_the_card(self):
        self.scan('其他材料/采购合同的异议.pdf', 10)
        with fitz.open() as doc:
            for _ in range(14):
                doc.new_page().insert_text((30, 60), '采购合同 交付日期：2025年1月1日', fontname='china-s')
            doc[10].insert_text((30, 90), '其他事项按双方商定的方案履行。\n' * 40 +
                                '签订日期：二〇二四年十二月三日', fontname='china-s')
            doc.save(self.root / '采购合同.pdf')
        self.call.return_value = ('签订日见【依据1】。', '', 'deepseek-flash')
        with patch('backend.ai_capabilities.resolve_image_input', AsyncMock(return_value=True)), \
             patch('backend.file_vision.read_visual_pages', AsyncMock(return_value=[{'chunk_text':'异议'}])):
            result = self.combined_request(question='采购合同是哪天签的？').json()
        self.assertIn('二〇二四年十二月三日', self.planner.await_args.args[1][1]['content'])
        card = result['cited_sources'][0]
        self.assertIn('第 11 页', card['locator'])
        self.assertIn('二〇二四年十二月三日', card['quote'])

    def test_date_lookup_uses_parent_of_numbered_original_and_requested_act(self):
        self.scan('工程鉴定报告/01.pdf', 1)
        (self.root / '报告台账.txt').write_text('登记日期：2024年5月2日')
        (self.root / '工程鉴定报告异议.txt').write_text('异议出具日期：2024年6月8日')
        page = '原合同签订日期：2023年1月1日。' + '工程鉴定事项。' * 110 + '本报告出具日期：2024年4月30日。'
        self.call.return_value = ('出具日期见 [FILE:1]。', '', 'deepseek-flash')
        with patch('backend.ai_capabilities.resolve_image_input', AsyncMock(return_value=True)), \
             patch('backend.file_vision.read_visual_pages', AsyncMock(return_value=[{'chunk_text': page}])):
            result = self.ask(question='工程鉴定报告何时出具？')
            self.assertIn('本报告出具日期：2024年4月30日', self.planner.await_args.args[1][1]['content'])
            card = result['cited_sources'][0]
            self.assertEqual(card['source'], '工程鉴定报告/01.pdf')
            self.assertIn('2024年4月30日', card['quote'])
            self.assertNotIn('2023年1月1日', card['quote'])
            self.assertTrue(card['unverified_text'])
            self.ask(question='工程鉴定报告异议何时出具？')
            self.assertIn('异议出具日期：2024年6月8日', self.call.await_args.args[1][1]['content'])

    def test_party_account_survives_pleading_copies_and_reaches_combined_prompt(self):
        # An unlabelled two-page statement after a large run of matching titles.
        for index in range(105):
            self.scan(f'{index:03d}/青藤公司答辩状.pdf', 9)
        self.scan('附件卷/书面说明.pdf', 2)
        seen = []

        async def vision(items, *_):
            name, page = items[0]['name'], items[0]['visual_pages'][0] + 1
            seen.append((name, page))
            text = '青藤公司就装卸项目答辩。'
            if name == '书面说明.pdf':
                text = '项目背景。' if page == 1 else '装卸业务无需缴纳装卸税。青藤公司盖章。'
            return [{'chunk_text': text}]

        answer = AsyncMock(return_value=('原件写的是装卸税【依据1】。', '', 'deepseek-flash'))
        articles = Mock(return_value=([{'id': 5, 'title': '一般规则', 'content': '装卸服务费的一般标准。'}], []))
        with patch('backend.ai_capabilities.resolve_image_input', AsyncMock(return_value=True)), \
             patch('backend.file_vision.read_visual_pages', vision), \
             patch.object(main, '_search_ask_articles', articles), \
             patch.object(main, '_case_folder_plan', self.planner), \
             patch.object(main, '_call_ai_answer_with_continuation', answer), \
             patch.object(main, '_plan_ask_intent', AsyncMock(return_value={'status':'skipped'})):
            response = self.client.post('/api/ask-combined', data={**self.form, 'focus_case_id':701,
                'sources':'knowledge,files', 'question':'青藤公司关于装卸服务费的问题是怎么说的？'})
        self.assertEqual(response.status_code, 200, response.text[:300])
        result = response.json()
        self.assertEqual(result['file_reading']['discovered'], 106)
        self.assertEqual(result['file_reading']['opened'], 2)
        self.assertEqual(len(seen), 4)
        self.assertIn(('书面说明.pdf', 2), seen)
        self.assertIn(('青藤公司答辩状.pdf', 9), seen)
        self.assertTrue(any('不能混同' in note for note in result['warnings']))
        source = result['cited_sources'][0]
        self.assertEqual(source['source'], '附件卷/书面说明.pdf')
        self.assertIn('第 2 页', source['locator'])
        self.assertIn('无需缴纳装卸税', source['quote'])
        self.assertNotIn('一般标准', answer.await_args.args[1][1]['content'])
        articles.assert_called_once()
        self.planner.assert_awaited_once()
        answer.assert_awaited_once()
        self.parser.assert_not_called()

    @unittest.skipUnless(importlib.util.find_spec('cv2'), 'optional local image matcher')
    def test_interior_page_becomes_a_combined_citation_among_competing_scans(self):
        from tests.benchmark_case_folder_recall import middle_pages, write_source
        case = list(middle_pages())[8]
        for i in range(143):
            self.scan(f'资料{i:03d}/岚谷厂答辩状.pdf', 9)
        transcriptions, seen = {}, []
        source = '重要证据/情况说明.pdf'
        write_source(self.root, source, case.scan_packet, range(1, 15), transcriptions)

        async def vision(items, *_):
            key = (items[0]['name'], items[0]['visual_pages'][0] + 1)
            seen.append(key)
            return [{'chunk_text': transcriptions.get(key, '岚谷厂就设备租赁合同的问题答辩。')}]

        self.call.return_value = ('原文见【依据1】。', '', 'deepseek-flash')
        with patch('backend.ai_capabilities.resolve_image_input', AsyncMock(return_value=True)), \
             patch('backend.file_vision.read_visual_pages', vision):
            response = self.combined_request(question=case.question)
        self.assertEqual(response.status_code, 200, response.text[:300])
        result = response.json()
        self.assertEqual(result['file_reading']['discovered'], 144)
        self.assertEqual(result['file_reading']['local_shape_pages'], 12)
        self.assertEqual(result['file_reading']['vision_pages'], len(seen))
        self.assertLessEqual(len(seen), 5)
        self.assertIn(('情况说明.pdf', case.page), seen)
        self.assertIn(case.fact, self.call.await_args.args[1][1]['content'])
        first = result['cited_sources'][0]
        self.assertEqual(first['source'], source)
        self.assertIn(f'第 {case.page} 页', first['locator'])
        self.assertIn(case.fact, first['quote'])
        self.planner.assert_awaited_once()
        self.call.assert_awaited_once()
        self.parser.assert_not_called()

    def test_local_scan_clues_never_substitute_for_verified_vision(self):
        (self.root / '说明书.txt').write_text('设备操作说明。')
        for i in range(1, 9):
            self.scan(f'附件{i}.pdf', 1, caption='Page 1')
        probe = Mock(side_effect=['其他资料', '青木厂关于售后服务的承诺，线索专用'])
        vision = AsyncMock(return_value=[{'chunk_text': '青木厂承诺提供售后服务一年。'}])
        with patch('backend.case_page_reader.local_scan_head', probe), \
             patch('backend.ai_capabilities.resolve_image_input', AsyncMock(return_value=True)), \
             patch('backend.file_vision.read_visual_pages', vision):
            result = self.ask(question='青木厂对售后服务有何承诺？')
        self.assertEqual(probe.call_count, 2)
        vision.assert_awaited_once()
        self.assertEqual(vision.await_args.args[0][0]['name'], '附件2.pdf')
        self.assertIn('售后服务一年', str(self.call.await_args))
        self.assertNotIn('线索专用', str((self.call.await_args, self.planner.await_args, result)))
        self.assertEqual(result['file_reading']['opened'], 2)
        self.assertTrue(any('页首' in line for line in result['research_trace']))

    def test_unstructured_question_looks_beyond_the_only_matching_rebuttal(self):
        self.scan('针对栖林厂仓库搬迁的答辩状.pdf', 9)
        self.scan('会议附件/文件六.pdf', 4)
        question = '撤场时东西搬去了哪个库房，栖林厂开会提过吗？'
        seen = []

        async def vision(items, *_):
            pair = items[0]['name'], items[0]['visual_pages'][0] + 1
            seen.append(pair)
            text = '不同意栖林厂提出的搬迁方案。'
            if pair[0] == '文件六.pdf':
                text = '会议记录。' if pair[1] == 1 else '栖林厂确认已经入库北仓。'
            return [{'chunk_text': text}]

        with patch('backend.ai_capabilities.resolve_image_input', AsyncMock(return_value=True)), \
             patch('backend.file_vision.read_visual_pages', vision):
            self.ask(question=question)
        self.assertIn(('文件六.pdf', 4), seen)
        self.assertLessEqual(len(seen), 5)
        self.assertIn('入库北仓', str(self.call.await_args))
        with patch('backend.ai_capabilities.resolve_image_input', AsyncMock(return_value=False)):
            response = self.client.post(self.url+'ask', data={**self.form, 'question':question})
        self.assertEqual(response.status_code, 409, response.text[:300])
        files = response.json()['detail']['files']
        self.assertIn({'name':'会议附件/文件六.pdf', 'pages':[1, 4]}, files)
        self.assertLessEqual(sum(len(f['pages']) for f in files), 5)

    def test_negative_response_keeps_rebuttal_distinct_and_warns_on_missing_speaker(self):
        (self.root/'第三方答辩状.txt').write_text('不同意青山公司关于返修期限的主张。')
        (self.root/'证据清单.txt').write_text('证明目的为青山公司同意返修。')
        result = self.ask(question='青山公司对返修期限作何答复？')
        self.assertTrue(any('他人转述' in note for note in result['warnings']))
        self.assertIn('反驳人', str(self.call.await_args))

    def test_warm_copies_do_not_exclude_signed_scan_or_expand_ocr_grant(self):
        for i in range(40):
            (self.root/f'甲方的交货期限说明{i}.txt').write_text('甲方在核对交货期限。')
        self.scan('签章版/说明.pdf', 2)
        self.scan('甲方答辩状.pdf', 8)
        form = {**self.form, 'question': '甲方对交货期限作何解释？'}
        with patch('backend.ai_capabilities.resolve_image_input', AsyncMock(return_value=False)):
            challenge = self.client.post(self.url+'ask', data=form)
            self.assertEqual(challenge.status_code, 409, challenge.text[:200])
            detail = challenge.json()['detail']
            self.assertEqual({i['name']: i['pages'] for i in detail['files']},
                             {'签章版/说明.pdf': [1, 2], '甲方答辩状.pdf': [1, 8]})
            actual = []
            def parse(path, consent):
                if consent:
                    actual.append(path.name)
                    return {'content':'交货期限为签收后十日。'}
                return main._parse_case_local_file(path, consent)
            self.parser.side_effect = parse
            result = self.ask(question=form['question'], case_ocr_grant=detail['grant'])
            self.assertEqual(sorted(actual), ['page-1.png', 'page-1.png', 'page-2.png', 'page-8.png'])
            self.assertEqual(result['file_reading']['ocr_pages'], 4)
            self.assertTrue(any(r['source']=='签章版/说明.pdf' for r in result['sources']))
            self.assertGreaterEqual(result['file_reading']['cached'], 1)

    def test_1000_pdfs_directory_only_preparation_and_cross_reference(self):
        with fitz.open() as other:
            other.new_page().insert_text((30, 50), 'Unrelated original')
            data = other.tobytes()
        for i in range(1, 999):
            (self.root/f'{i:04}.pdf').write_bytes(data)
        for name, wording in [('0999-租赁合同.pdf', '租金10000元，变更详见附件编号1000。'), ('1000.pdf','补充协议租金8000元。')]:
            with fitz.open() as doc:
                doc.new_page().insert_text((30, 50), 'title')
                doc.new_page().insert_text((30, 50), wording, fontname='china-s')
                doc.save(self.root/name)
        with patch('backend.case_folder_materials._manifest', side_effect=AssertionError('selection must be lazy')):
            response = self.client.post(self.url+'ai/prepare', json={'paths':['__CASE_ROOT__']})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['files'])
        self.assertFalse(response.json()['truncated'])
        self.call.assert_not_awaited()
        self.planner.assert_not_awaited()
        result = self.ask()
        report = result['file_reading']
        self.assertEqual((report['discovered'], report['opened'], report['vision_pages'], report['ocr_pages']), (1000,2,0,0))
        self.assertFalse(report['complete'])
        self.parser.assert_not_called()
        prompt = self.call.await_args.args[1][1]['content'].replace(' ', '')
        self.assertIn('8000', prompt)
        self.assertNotIn('Unrelated', prompt)
        self.assertNotIn('已提供全部提取文本', prompt)
        self.assertTrue(any(row['locator']=='第 2 页' and row['source']=='1000.pdf' for row in result['sources']))

    def test_subfolders_defer_and_deduplicate_large_mixed_selection_for_count_and_full_review(self):
        (self.root / '卷一/小卷').mkdir(parents=True)
        (self.root / '卷二/子卷').mkdir(parents=True)
        expected = [f'卷一/{n:03}.txt' for n in range(101)] + ['卷一/小卷/回执.txt', '卷二/子卷/租赁合同.txt', '附件.txt']
        for n, name in enumerate(expected):
            (self.root / name).write_text(f'原件序号{n}。')
        (self.root / '卷二/子卷/租赁合同.txt').write_text('每月租金4261元。')
        output = get_case_folder_names(main.get_db, self.root)['ai_answer']
        for name in ('卷二/租赁合同.txt', '卷一副本/租赁合同.txt', '卷一/.秘密/合同.txt',
                     '卷一/~$合同.txt', f'卷一/{output}/答复.txt'):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('选区外的租金')
        paths = ['卷一/小卷/', '卷一/小卷/回执.txt', '卷一/', '卷二/子卷/', '附件.txt', '卷一/']
        with patch('backend.case_folder_materials._manifest', side_effect=AssertionError('no enumeration in prepare')):
            response = self.client.post(self.url+'ai/prepare', json={'paths':paths})
        self.assertEqual(response.status_code, 200, response.text[:300])
        prepared = response.json()
        self.assertTrue(prepared['deferred'])
        self.assertFalse(prepared['whole_case'])
        self.assertCountEqual(prepared['paths'], ['卷一/', '卷二/子卷/', '附件.txt'])
        for key in ('items', 'files', 'consent_required', 'truncated'):
            self.assertFalse(prepared[key])
        count = dict(question='本案有多少份文件？', paths=json.dumps(paths))
        combined = self.combined_request(**count)
        self.assertEqual(combined.status_code, 200, combined.text[:300])
        for result in (self.ask(**count), combined.json()):
            self.assertEqual(result['file_reading']['discovered'], len(expected))
            self.assertEqual(result['file_reading']['opened'], 0)
            self.assertIn(str(len(expected)), result['answer'])
            self.assertIn('所选范围', result['answer'])
        self.parser.assert_not_called()
        self.call.assert_not_awaited()
        self.planner.assert_not_awaited()
        smart = self.ask(paths=json.dumps(prepared['paths']))
        self.assertEqual(smart['file_reading']['discovered'], len(expected))
        self.assertLess(smart['file_reading']['opened'], len(expected))
        self.assertIn('4261', str(self.call.await_args))
        full = self.ask(paths=json.dumps(paths), case_read_mode='full')
        self.assertTrue(full['file_reading']['complete'])
        self.assertEqual(full['file_reading']['opened'], len(expected))
        self.assertCountEqual([item['source'] for item in full['sources']], expected)
        self.assertNotIn('选区外的租金', str(self.call.await_args_list))

    def test_subfolder_smart_and_combined_ignore_other_volumes_even_with_warm_cache(self):
        chosen = '卷二/子卷/租赁合同.txt'
        (self.root / chosen).parent.mkdir(parents=True)
        (self.root / chosen).write_text('租赁合同约定每月租金为8100元。')
        (self.root / '卷二/租赁合同旧版.txt').write_text('租赁合同约定每月租金为9381元。')
        self.ask(case_read_mode='full')
        self.call.reset_mock()
        self.call.return_value = ('每月租金为8100元。【依据1】', '', 'deepseek-flash')
        selected = json.dumps(['卷二/子卷/'])
        direct = self.ask(paths=selected)
        self.assertEqual(direct['file_reading']['mode'], 'smart')
        self.assertEqual([item['source'] for item in direct['sources']], [chosen])
        for mode in ('smart', 'full'):
            response = self.combined_request(paths=selected, case_read_mode=mode)
            self.assertEqual(response.status_code, 200, response.text[:300])
            result = response.json()
            self.assertEqual(result['file_reading']['mode'], mode)
            self.assertEqual(result['file_reading']['discovered'], 1)
            self.assertEqual(result['cited_sources'][0]['source'], chosen)
        self.assertIn('8100', str(self.call.await_args_list))
        self.assertNotRegex(str((self.planner.await_args_list, self.call.await_args_list)), '旧版|9381')

    def test_subfolder_aliases_count_once_but_distinct_directories_survive(self):
        # APFS often aliases these spellings. Other volumes may keep all four.
        paths = []
        created = 0
        for name in ('VolA', 'vola', 'Café', 'Cafe\u0301'):
            folder = self.root / name
            if not folder.exists():
                folder.mkdir()
                created += 1
                (folder / '原件.txt').write_text(f'卷宗编号{created}。')
            paths.extend([name+'/', name+'/原件.txt'])
        prepared = self.client.post(self.url+'ai/prepare', json={'paths':paths})
        self.assertEqual(prepared.status_code, 200, prepared.text[:300])
        self.assertEqual(len(prepared.json()['paths']), created)
        result = self.ask(paths=json.dumps(paths), case_read_mode='full')
        self.assertEqual(result['file_reading']['opened'], created)
        self.assertEqual(len(result['sources']), created)

    def test_subfolder_missing_or_invalid_selection_never_falls_back_to_case_root(self):
        (self.root / '卷一').mkdir()
        (self.root / '卷一/合同.txt').write_text('有效材料')
        (self.root / '租赁合同.txt').write_text('选区外材料')
        (self.root / '空卷').mkdir()
        (self.root / '.隐藏').mkdir()
        output = get_case_folder_names(main.get_db, self.root)['ai_answer']
        (self.root / output).mkdir(exist_ok=True)
        for bad in ('__CASE_ROOT__', '/', '../', '卷一/已移走.txt', '不存在/', '.隐藏/', output+'/', '租赁合同.txt/'):
            with self.subTest(bad=bad):
                paths = ['卷一/', bad]
                prepared = self.client.post(self.url+'ai/prepare', json={'paths':paths})
                asked = self.client.post(self.url+'ask', data={**self.form, 'paths':json.dumps(paths)})
                self.assertIn(prepared.status_code, (400, 409))
                self.assertIn(asked.status_code, (400, 409))
        empty = self.client.post(self.url+'ask', data={**self.form, 'paths':json.dumps(['空卷/'])})
        self.assertEqual(empty.status_code, 422)
        # A selected file may have been replaced by a directory since preparation.
        (self.root / '租赁合同.txt').rename(self.root / '旧版.txt')
        (self.root / '租赁合同.txt').mkdir()
        (self.root / '租赁合同.txt/未选择.txt').write_text('新增材料')
        for selected in (['租赁合同.txt'], ['卷一/', '租赁合同.txt']):
            changed = self.client.post(self.url+'ask', data={**self.form, 'paths':json.dumps(selected)})
            self.assertEqual(changed.status_code, 400)
        stale = self.combined_request(paths=json.dumps(['卷一/', '不存在/']))
        self.assertEqual(stale.status_code, 409, stale.text[:300])
        self.parser.assert_not_called()
        self.planner.assert_not_awaited()
        self.call.assert_not_awaited()

    def test_subfolder_picker_and_retrieval_exclude_links_and_nested_output(self):
        output = get_case_folder_names(main.get_db, self.root)['ai_answer']
        source = self.root / '卷一'
        (source / output).mkdir(parents=True)
        (source / '合同.txt').write_text('租金8100元。')
        (source / output / '合同回复.txt').write_text('非原件')
        (source / '.合同.txt').write_text('隐藏材料')
        (self.root / '其他卷').mkdir()
        (self.root / '其他卷/合同.txt').write_text('其他卷原件')
        (source / '合同链接').symlink_to(self.root / '其他卷', target_is_directory=True)
        with patch.object(case_files, '_spotlight_metadata', return_value={}):
            listing = self.client.get(self.url+'list', params={'path':'卷一', 'show_hidden':True}).json()
            search = self.client.get(self.url+'search', params={'q':'合同', 'show_hidden':True}).json()
        for data in (listing, search):
            self.assertIn(output, data['work_output_names'])
            marked = {row['path']:row['ai_excluded'] for row in data['items']}
            self.assertFalse(marked['卷一/合同.txt'])
            self.assertTrue(marked['卷一/.合同.txt'])
            self.assertTrue(marked['卷一/合同链接'])
            self.assertTrue(marked[f'卷一/{output}' + ('/合同回复.txt' if data is search else '')])
        result = self.ask(paths=json.dumps(['卷一/']), case_read_mode='full')
        self.assertEqual([item['source'] for item in result['sources']], ['卷一/合同.txt'])
        for path in ('卷一/合同链接/', '卷一/合同链接/合同.txt'):
            response = self.client.post(self.url+'ai/prepare', json={'paths':['卷一/',path]})
            self.assertEqual(response.status_code, 400)

    def test_combined_retrieves_beyond_100_and_reuses_cache(self):
        for i in range(120):
            (self.root / f'{i:03}.txt').write_text('无关材料')
        target = self.root / '租赁合同.txt'
        target.write_text('独有条款：月租金为9000元。')
        self.ask()
        self.assertEqual(self.parser.call_count,1)
        answer = AsyncMock(return_value=('租金为9000元。【依据1】','','deepseek-flash'))
        with patch.object(main,'_case_folder_plan',self.planner), patch.object(main,'_call_ai_answer_with_continuation',answer), \
             patch.object(main,'_parse_case_local_file',self.parser), patch.object(main,'_plan_ask_intent',AsyncMock(return_value={'status':'skipped'})):
            response = self.client.post('/api/ask-combined', data={**self.form, 'focus_case_id':701,
                    'files_kind':'case', 'sources':'files', 'case_hub':'true','question':'独有条款怎么写？'})
        self.assertEqual(response.status_code,200,response.text[:400])
        result = response.json()
        self.assertEqual(result['file_reading']['cached'],1)
        self.assertEqual(result['cited_sources'][0]['source'],target.name)
        self.assertEqual(result['cited_sources'][0]['case_id'],701)
        self.assertEqual(self.parser.call_count,1)
        target.write_text('租金变更为11000元。')
        updated = self.ask()
        self.assertEqual(updated['file_reading']['cached'],0)
        self.assertIn('11000',self.call.await_args.args[1][1]['content'])

    def test_combined_contract_date_reuses_index_on_older_desktop_python(self):
        for i in range(110):
            (self.root / f'资料{i}.txt').write_text('收件回执')
        target = self.root / '采购合同.txt'
        target.write_text('本合同签订日期为2024年2月29日。')
        form = {**self.form, 'question':'合同是什么时候签的', 'focus_case_id':701,
                'files_kind':'case', 'sources':'knowledge,files', 'kb_scope':'{"type":"section"}',
                'case_hub':'true'}
        answer = AsyncMock(return_value=('合同签订于2024年2月29日。【依据1】', '', 'deepseek-flash'))
        with patch.object(main, '_case_folder_plan', self.planner), \
             patch.object(main, '_call_ai_answer_with_continuation', answer), \
             patch.object(main, '_call_ai_with_fallback', AsyncMock(return_value=({}, 'm'))), \
             patch.object(main, '_extract_ai_choice', return_value=('采购合同签订日期', '', 'stop')), \
             patch.object(main, '_search_ask_articles', return_value=([], [])), \
             patch.object(main, '_parse_case_local_file', self.parser), \
             patch.object(main, '_plan_ask_intent', AsyncMock(return_value={'status':'skipped'})), \
             patch('hashlib.file_digest', create=True, side_effect=AssertionError('Unavailable on Python 3.8')):
            for cached in (0, 1):
                response = self.client.post('/api/ask-combined', data=form)
                self.assertEqual(response.status_code, 200, response.text[:300])
                result = response.json()
                self.assertEqual(result['file_reading']['cached'], cached)
                self.assertEqual(result['cited_sources'][0]['source'], target.name)
                self.assertIn('2024年2月29日', result['cited_sources'][0]['quote'])
        self.assertEqual(self.parser.call_count, 1)

    def test_folder_planner_timeout_retains_original(self):
        (self.root/'租赁合同.txt').write_text('合同租金每月1000元。')
        (self.root/'回执.txt').write_text('已收悉。')
        self.planner.side_effect = asyncio.TimeoutError()
        result = self.ask()
        self.assertTrue(any('未完成追加检索' in w for w in result['warnings']))
        self.assertIn('每月1000元', str(self.call.await_args))

    def test_followup_plan_search_and_calculation_ignore_outside_files_and_commands(self):
        (self.root / '租赁合同.txt').write_text('原租金1000元，后来由双方确认。')
        (self.root / '明细').mkdir()
        (self.root / '明细/确认函.txt').write_text('后续实际支付为800元。')
        (self.base/'秘密.txt').write_text('outside')
        (self.root/'.隐藏.txt').write_text('hidden')
        out = self.root/get_case_folder_names(main.get_db, self.root)['ai_answer']
        out.mkdir(exist_ok=True)
        (out/'租赁合同.txt').write_text('generated')
        nested = self.root / '明细' / out.name
        nested.mkdir()
        (nested/'租赁合同.txt').write_text('nested generated material')
        (self.root/'外链').symlink_to(self.base, target_is_directory=True)
        (self.root/'链接.txt').symlink_to(self.base/'秘密.txt')
        self.planner.side_effect = [
            (json.dumps({'calls':[{'tool':'find','query':'确认函'},{'tool':'read','id':'../秘密.txt'},{'tool':'bash'}]}),'','m'),
            ('{"calls":[{"tool":"calculate","expression":"1000-800"}]}','','m'),
            ('{"calls":[]}', '', 'm')]
        result = self.ask()
        self.assertEqual(result['file_reading']['discovered'],2)
        self.assertEqual(result['file_reading']['opened'],2)
        self.assertTrue(any('忽略' in s for s in result['warnings']))
        prompt = self.call.await_args.args[1][1]['content']
        self.assertIn('确认函',prompt)
        self.assertIn('1000-800 = 200',prompt)
        self.assertNotRegex(prompt,'outside|generated|hidden')
        self.assertEqual((self.base/'秘密.txt').read_text(),'outside')

    def test_folder_index_reuses_snapshot_digest_and_chunks_on_cold_and_warm_reads(self):
        import hashlib
        path = self.root / '租赁合同.txt'
        path.write_text('每月租金9000元。' + '甲方须在月末前缴纳租金。' * 730, encoding='utf8')
        prompts = []
        for cached in (0, 1):
            with self.subTest(cached=cached), \
                 patch.object(case_files, '_file_sha256', wraps=case_files._file_sha256) as rehash, \
                 patch.object(case_files, '_document_chunks', wraps=case_files._document_chunks) as split:
                report = self.ask()['file_reading']
                self.assertEqual(report['cached'], cached)
                self.assertGreater(report['spans'], 1)
                prompts.append(self.call.await_args.args[1][-1]['content'])
                rehash.assert_not_called()
                split.assert_called_once()
        self.assertEqual(prompts[0], prompts[1])
        self.assertEqual(self.parser.call_count, 1)
        with main.get_db() as conn:
            row = conn.execute('SELECT sha256 FROM case_manager_local_file_index WHERE case_id=? AND relative_path=?',
                               (701, path.name)).fetchone()
        self.assertEqual(row[0], hashlib.sha256(path.read_bytes()).hexdigest())

    def test_same_size_and_timestamp_replacement_and_question_asking_for_filename(self):
        target = self.root / '租赁合同.txt'
        target.write_text('每月租金9000元。')
        original = target.stat()
        self.ask()
        target.write_text('每月租金5500元。')
        os.utime(target, ns=(original.st_atime_ns, original.st_mtime_ns))
        result = self.ask(question='请给出租赁合同中约定的租金并附文件名')
        self.assertEqual(result['file_reading']['opened'], 1)
        self.assertEqual(result['file_reading']['cached'], 0)
        prompt = self.call.await_args.args[1][1]['content']
        self.assertIn('5500', prompt)
        self.assertNotIn('9000', prompt)

    def test_full_mode_keeps_readable_evidence_when_office_archive_is_broken(self):
        (self.root / '租赁合同.txt').write_text('每月租金6400元。')
        with zipfile.ZipFile(self.root / '缺少正文.docx', 'w') as archive:
            archive.writestr('word/header1.xml', '<header/>')
        with zipfile.ZipFile(self.root / '损坏正文.docx', 'w') as archive:
            archive.writestr('word/document.xml', '<incomplete')
        result = self.ask(case_read_mode='full')
        self.assertFalse(result['file_reading']['complete'])
        self.assertEqual(result['file_reading']['failed'], 2)
        self.assertIn('6400', self.call.await_args.args[1][1]['content'])

    def test_full_review_batches_keep_last_file_and_all_source_numbers(self):
        for i in range(110):
            (self.root / f'{i:03}.txt').write_text(f'编号{i:03}，' + '匿名测试文字。' * 12)
        with patch('backend.ai_context.model_budget', return_value=16000):
            result = self.ask(case_read_mode='full')
        self.assertTrue(result['file_reading']['complete'])
        self.assertGreater(result['file_reading']['batches'], 1)
        prompts = '\n'.join(c.args[1][1]['content'] for c in self.call.await_args_list[:-1])
        for i in range(110):
            self.assertIn(f'[FILE:{i+1}] 《{i:03}.txt》', prompts)
            self.assertIn(f'编号{i:03}，', prompts)

    def test_full_mode_reads_every_file_and_reports_unreadable(self):
        for i in range(103):
            (self.root / f'{i:03}.txt').write_text(f'原件编号{i}，以原文为准。')
        result = self.ask(case_read_mode='full')
        self.assertTrue(result['file_reading']['complete'])
        self.assertEqual(result['file_reading']['opened'],103)
        self.assertEqual(len(result['sources']),103)
        self.assertIn('原件编号102',self.call.await_args.args[1][1]['content'])
        self.planner.assert_not_awaited()
        (self.root / '坏文件.pdf').write_bytes(b'broken')
        result = self.ask(case_read_mode='full')
        self.assertFalse(result['file_reading']['complete'])
        self.assertEqual(result['file_reading']['failed'],1)
        self.assertTrue(any('未覆盖' in s for s in result['warnings']))

    def test_replacement_during_planning_blocks_final_answer(self):
        target = self.root / '租赁合同.txt'
        target.write_text('原件')
        (self.root / 'other.txt').write_text('其他')
        async def replace(*args):
            target.write_text('已替换的材料')
            return '{"calls":[]}', '', 'm'
        self.planner.side_effect = replace
        response = self.client.post(self.url+'ask',data=self.form)
        self.assertEqual(response.status_code,409)
        self.call.assert_not_awaited()

    def test_filename_only_does_not_open_or_transcribe(self):
        (self.root/'判决书.jpg').write_bytes(b'not an image')
        result = self.ask(question='列出判决书的文件名')
        self.assertEqual(result['file_reading']['opened'],0)
        self.assertEqual(result['sources'][0]['source'],'判决书.jpg')
        self.planner.assert_not_awaited()
        self.parser.assert_not_called()

    def test_complete_short_text_skips_planning_but_not_the_answer_or_citations(self):
        (self.root/'采购合同.txt').write_text('约定交付日期为3月10日。')
        (self.root/'采购合同补充协议.txt').write_text('交付日期变更为4月2日。')
        self.call.return_value = ('补充协议将交付日期改为4月2日[FILE:2]。', '', 'deepseek-flash')
        result = self.ask(question='采购合同约定的交付日期是哪天？')
        self.planner.assert_not_awaited()
        self.call.assert_awaited_once()
        self.assertIn('3月10日', str(self.call.await_args))
        self.assertIn('4月2日', result['cited_sources'][0]['quote'])
        self.assertEqual(result['file_reading']['opened'], 2)
        self.assertFalse(result['file_reading']['complete'])
        # Do not infer that an opaque third file contains no amendment.
        (self.root/'0001.txt').write_text('双方确认最终交付时间为5月1日。')
        self.ask(question='采购合同约定的交付日期是哪天？')
        self.planner.assert_awaited()
        self.assertNotIn('"tool":"table"', self.planner.await_args.args[1][0]['content'])

    def test_small_selection_uses_subject_in_text_to_link_a_receipt(self):
        (self.root/'签收清单.txt').write_text('货签甲号，签收人星湖。货签乙号，签收人鹭山。')
        (self.root/'附件零一.txt').write_text('木棉书柜对应货签乙号。')
        self.call.return_value = ('木棉书柜对应乙号，签收人鹭山[FILE:1][FILE:2]。', '', 'deepseek-flash')
        result = self.ask(question='木棉书柜由谁签收？')
        self.assertEqual(result['file_reading']['opened'], 2)
        self.assertEqual({c['source'] for c in result['cited_sources']}, {'签收清单.txt', '附件零一.txt'})
        self.planner.assert_not_awaited()
        self.assertIn('对应货签乙号', str(self.call.await_args))
        self.assertIn('签收人鹭山', str(self.call.await_args))

    def test_calculation_keeps_the_planner_but_does_not_review_an_empty_shortlist(self):
        (self.root/'押金协议.txt').write_text('押金500元。')
        (self.root/'押金协议补充条款.txt').write_text('退还300元。')
        self.planner.side_effect = [
            ('{"calls":[{"tool":"review","focus":"差额"},{"tool":"calculate","expression":"500-300"}]}', '', 'm'),
            ('{"calls":[]}', '', 'm')]
        self.ask(question='按押金协议计算尚欠金额')
        self.assertIn('500-300 = 200', str(self.call.await_args))
        self.assertFalse(any('子问题仍需' in str(c) for c in self.planner.await_args_list))

    def test_table_tool_and_two_parallel_reviewers(self):
        (self.root/'租金流水.csv').write_text('月份,金额\n2026-01,120\n2026-01,121\n')
        (self.root/'租赁合同.txt').write_text('两笔租金')
        # Keep actual unread alternatives in the shortlist for both reviewers.
        for i in range(3):
            (self.root/f'租赁合同租金补充材料{i}.txt').write_text('其他租金材料。')
        active = 0
        peak = 0
        async def plan(model, messages):
            nonlocal active, peak
            if '子问题仍需' in messages[0]['content']:
                active += 1
                peak = max(peak,active)
                await asyncio.sleep(.02)
                active -= 1
                return '{"ids":[1]}', '', model
            data = json.loads(messages[1]['content'])
            n = next(i for i,name in data['目录候选(编号,相对路径)'] if name.endswith('.csv'))
            return json.dumps({'calls':[{'tool':'table','id':n,'sum':'金额'},
                               {'tool':'review','focus':'流水'},{'tool':'review','focus':'租赁合同'}]}), '', model
        self.planner.side_effect = plan
        result = self.ask(question='汇总租金流水，核对租赁合同')
        self.assertEqual(peak,2)
        self.assertIn('241',self.call.await_args.args[1][1]['content'])
        self.assertTrue(any('表格本地计算' in row['locator'] for row in result['sources']))

    def test_page_requested_by_user_goes_straight_to_original_without_unrelated_scans(self):
        with fitz.open() as doc:
            for i in range(145):
                page = doc.new_page()
                page.insert_text((20, 40), 'PAID 6398' if i == 136 else 'unrelated')
            doc.save(self.root/'证据册.pdf')
        (self.root/'另一份判决书.pdf').write_bytes(b'broken')
        result = self.ask(question='只读《证据册.pdf》第137页，收款金额是多少？')
        self.assertEqual([s['locator'] for s in result['sources']], ['第 137 页'])
        self.assertEqual(result['file_reading']['searched_pages'], 0)
        self.assertIn('6398', self.call.await_args.args[1][1]['content'])
        self.planner.assert_not_awaited()
        bad = self.client.post(self.url+'ask', data={**self.form, 'question':'只读《证据册.pdf》第200页，收款金额是多少？'})
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(self.call.await_count, 1)

    def test_body_search_finds_clue_even_if_filename_matches_another_source(self):
        (self.root/'租赁合同.txt').write_text('原租金9000元。')
        (self.root/'押金问题.txt').write_text('本文件不包含补充约定。')
        for i in range(130):
            (self.root/f'{i:03}.txt').write_text('无特别说明。')
        (self.root/'999.txt').write_text('押金问题以本函为准，押金调整为2300元。')
        self.planner.side_effect = [('{"calls":[{"tool":"grep","query":"押金问题"}]}', '', 'm'),
                                    ('{"calls":[]}', '', 'm')]
        result = self.ask()
        self.assertIn('2300', self.call.await_args.args[1][1]['content'])
        self.assertTrue(any(s['source']=='999.txt' for s in result['sources']))

    def test_uncached_word_table_is_searchable_without_a_filename_hint(self):
        from docx import Document
        for i in range(110):
            (self.root/f'{i:03}.txt').write_text('无关材料')
        with zipfile.ZipFile(self.root/'003.docx', 'w') as archive:
            archive.writestr('word/document.xml', '<incomplete')
        doc = Document()
        doc.add_paragraph('民事文书')
        table = doc.add_table(rows=1, cols=2)
        table.cell(0, 0).text = '押金退付凭证'
        table.cell(0, 1).text = '押金退付168元'
        doc.save(self.root/'987.docx')
        result = self.ask(question='押金退付多少？')
        self.assertEqual(result['file_reading']['opened'], 1)
        self.assertEqual(result['file_reading']['vision_pages'], 0)
        self.assertEqual(result['sources'][0]['source'], '987.docx')
        self.assertIn('押金退付168元', self.call.await_args.args[1][1]['content'])
        self.assertEqual(self.parser.call_count, 1)

    def test_distinctive_identifier_finds_unlabelled_text_despite_generic_contract(self):
        (self.root/'租赁合同.txt').write_text('另有单据。')
        for i in range(124):
            (self.root/f'{i:03}.txt').write_text('未记载付款。')
        (self.root/'999.txt').write_text('流水号 ZPX94817；到账770元。')
        result = self.ask(question='租赁合同项下流水号 ZPX94817 对应哪笔款？')
        self.assertIn('770', self.call.await_args.args[1][1]['content'])
        self.assertLessEqual(result['file_reading']['opened'], 3)

    def test_targeted_read_uses_requested_term_beyond_first_twelve_chunks(self):
        (self.root/'租赁合同.txt').write_text(('合同约定。'*11000)+'终止清算专户807321。')
        (self.root/'另一文件.txt').write_text('其他')
        self.planner.side_effect = [('{"calls":[{"tool":"read","id":2,"query":"终止清算专户"}]}', '', 'm'),
                                    ('{"calls":[]}', '', 'm')]
        self.ask()
        self.assertIn('807321', self.call.await_args.args[1][1]['content'])

    def test_small_window_keeps_target_passage_in_long_document(self):
        (self.root/'租赁合同.txt').write_text('甲'*1900+'租赁合同租金约定为3817元。'+'乙'*1400)
        with patch('backend.ai_context.model_budget',return_value=12000):
            self.ask()
        self.assertIn('3817', str(self.call.await_args_list))

    def test_late_mutation_cannot_return_misleading_citations(self):
        target=self.root/'租赁合同.txt'
        target.write_text('原件内容')
        async def change(*args):
            target.write_text('已改写过')
            return '原件见[FILE:1]', '', 'm'
        self.call.side_effect=change
        response=self.client.post(self.url+'ask',data=self.form)
        self.assertEqual(response.status_code,409)

    def test_direct_audit_flags_inconsistent_field_and_removes_invented_reference(self):
        (self.root/'租赁合同.txt').write_text('合同总价：100万元。')
        self.call.return_value=('合同载明合同总价为120万元[FILE:1]。其他[FILE:99]。','','m')
        result=self.ask()
        self.assertNotIn('[FILE:99]',result['answer'])
        self.assertTrue(any('100万元' in s and '120万元' in s for s in result['warnings']))
        self.assertEqual(len(result['cited_sources']),1)

    def test_no_network_instruction_suppresses_web_search_even_if_source_ticked(self):
        (self.root/'租赁合同.txt').write_text('双方签订合同。')
        with patch.object(case_files,'_general_web_context',AsyncMock(return_value=('',[],'无结果'))) as web:
            self.ask(question='请勿联网，结合本案卷宗分析租赁合同。',include_public_web='true')
        web.assert_not_awaited()

    def test_only_named_document_restricts_planner_and_avoids_ambiguous_duplicates(self):
        (self.root/'租赁合同.txt').write_text('租金为7000元。')
        (self.root/'租赁合同草案.txt').write_text('无效草案中的租金。')
        result=self.ask(question='只读《租赁合同.txt》，租金是多少？')
        self.assertEqual(result['file_reading']['opened'], 1)
        self.assertNotIn('草案', str(self.call.await_args_list))
        self.planner.assert_not_awaited()
        (self.root/'备份').mkdir()
        (self.root/'备份/租赁合同.txt').write_text('旧版租赁合同')
        bad=self.client.post(self.url+'ask', data={**self.form,'question':'仅查阅《租赁合同.txt》，租金是多少？'})
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(self.call.await_count,1)
        result=self.ask(question='仅查阅《备份/租赁合同.txt》，租金是多少？')
        self.assertEqual(result['sources'][0]['source'],'备份/租赁合同.txt')

    def test_multiple_text_searches_scan_local_files_once_and_minimize_planner_payload(self):
        for i in range(60):
            (self.root/f'个人资料{i}.txt').write_text('无关文件')
        (self.root/'租赁合同.txt').write_text('另有补充材料。')
        (self.root/'01.txt').write_text('第一收据甲')
        (self.root/'02.txt').write_text('第二收据乙')
        self.planner.side_effect=[('{"calls":[{"tool":"grep","query":"第一收据"}]}','','m'),
                                  ('{"calls":[{"tool":"grep","query":"第二收据"}]}','','m'),
                                  ('{"calls":[]}', '', 'm')]
        result=self.ask()
        self.assertLessEqual(result['file_reading']['searched_text'],63)
        self.assertNotIn('个人资料', str(self.planner.await_args_list))
        self.assertIn('第一收据甲', str(self.call.await_args_list))
        self.assertIn('第二收据乙', str(self.call.await_args_list))
        self.assertIn('elapsed_ms', result['request_usage'])

    def test_full_review_does_not_ignore_new_evidence_arriving_during_synthesis(self):
        (self.root/'租赁合同.txt').write_text('租金1万元。')
        async def change(*args):
            (self.root/'补充协议.txt').write_text('合同已解除。')
            return '租金1万元[FILE:1]', '', 'm'
        self.call.side_effect=change
        result=self.client.post(self.url+'ask',data={**self.form,'case_read_mode':'full'})
        self.assertEqual(result.status_code,409)

    def test_cross_batch_numbers_cannot_be_laundered_by_final_synthesis(self):
        for i in range(55):
            (self.root/f'{i:03}.txt').write_text('本批材料约定租金。'*24)
        async def respond(model,messages):
            prompt=messages[1]['content']
            if '【完整分批阅读' in prompt:
                return ('仅本批可见的内容[FILE:1]' if '[FILE:1]' in prompt else '跨批次误引[FILE:1]'), '', model
            return '虚构补充出处[FILE:55]。实际引用[FILE:1]。', '', model
        self.call.side_effect=respond
        with patch('backend.ai_context.model_budget',return_value=16000):
            result=self.ask(case_read_mode='full')
        self.assertGreater(result['file_reading']['batches'],1)
        self.assertNotIn('跨批次误引[FILE:1]', self.call.await_args.args[1][1]['content'])
        self.assertNotIn('[FILE:55]', result['answer'])
        self.assertTrue(any('批' in s and '引用' in s for s in result['warnings']))

    def test_combined_follow_up_cannot_drop_explicit_document_restriction(self):
        (self.root/'付款.txt').write_text('付款金额168元')
        (self.root/'付款协议.txt').write_text('未选择的附件')
        for question in ('只读《付款.txt》，这份呢？', '仅使用"付款.txt"，这份呢？', '只读《付款.txt》，查“付款金额”'):
            with patch.object(main, '_resolve_follow_up_question', AsyncMock(return_value='付款协议的付款金额？')):
                response = self.combined_request(question=question)
            self.assertEqual(response.status_code, 200, response.text[:300])
            self.assertEqual(response.json()['file_reading']['opened'], 1)
        self.assertNotIn('未选择的附件', str(self.call.await_args_list))
        self.assertIn('付款金额168元', str(self.call.await_args_list))
        self.planner.assert_not_awaited()

    def test_explicit_range_with_repeated_page_labels_includes_the_middle(self):
        with fitz.open() as doc:
            for i in range(10):
                doc.new_page().insert_text((25, 36), f'PAGE-{i+1}')
            doc.save(self.root/'证据册.pdf')
        for label in ('第2页至第4页', '第2到第4页', '第2页—4页'):
            result = self.ask(question=f'只读《证据册.pdf》{label}，分别记录了什么？')
            self.assertEqual([s['locator'] for s in result['sources']], ['第 2 页','第 3 页','第 4 页'])
        bad = self.client.post(self.url+'ask', data={**self.form, 'question':'只读《证据册.pdf》第1页至第9页'})
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(self.call.await_count, 3)
        self.planner.assert_not_awaited()

    def test_only_these_non_contiguous_pages_do_not_disclose_neighbours(self):
        with fitz.open() as doc:
            for i in range(8):
                doc.new_page().insert_text((25, 36), f'PAGE-{i+1}')
            doc.save(self.root/'证据册.pdf')
        (self.root/'别的证据册.txt').write_text('别处')
        result=self.ask(question='请只读《证据册.pdf》第2、4页和第7页，分别记录了什么？')
        self.assertEqual([s['locator'] for s in result['sources']], ['第 2 页','第 4 页','第 7 页'])
        self.assertNotIn('PAGE-3', str(self.call.await_args_list))
        self.planner.assert_not_awaited()

    def test_only_named_table_still_allows_local_aggregation_without_sibling_paths(self):
        (self.root/'收款.csv').write_text('月份,金额\n1,180\n2,210')
        (self.root/'收款备份.csv').write_text('月份,金额\n1,450')
        self.planner.side_effect=[('{"calls":[{"tool":"table","id":1,"sum":"金额"}]}','','m'),
                                  ('{"calls":[]}', '', 'm')]
        result=self.ask(question='只读《收款.csv》，汇总金额')
        self.assertIn('390',str(self.call.await_args_list))
        self.assertNotIn('备份',str(self.planner.await_args_list))
        self.assertEqual(result['file_reading']['opened'],1)

    def test_pack_rechecks_bound_original_after_identifying_issues(self):
        from backend import ai_input
        original = self.root/'租赁合同.txt'
        original.write_text('租约有争议。')
        observed=[]
        async def identify(model, messages, **kwargs):
            observed.append(bool((ai_input.SCOPE.get() or {}).get('usage')))
            original.write_text('原件被替换。')
            return '解除合同', '', model
        with patch.object(main,'_call_ai_answer_with_continuation',identify), \
             patch.object(main,'_case_folder_plan',self.planner), \
             patch.object(main,'_load_fada_structured_items',return_value=[]):
            response=self.client.post('/api/case-hub/knowledge-pack',data={
                **self.form,'focus_case_id':701,'sources':'fada'})
        self.assertEqual(response.status_code,409,response.text[:300])
        self.assertIn('材料在检索期间', response.json()['detail'])
        self.assertEqual(observed,[True])

    def test_folder_count_uses_inventory_and_does_not_open_scans(self):
        for i in range(180):
            (self.root/f'合同扫描件{i}.jpg').write_bytes(b'not an image')
        result = self.ask(question='本案文件夹里一共有多少份文件？')
        self.assertEqual(result['file_reading']['opened'],0)
        self.assertIn('180', result['answer'])
        self.call.assert_not_awaited()
        self.planner.assert_not_awaited()
        self.parser.assert_not_called()
        with patch.object(main,'_call_ai_answer_with_continuation',self.call), \
             patch.object(main,'_plan_ask_intent',AsyncMock(return_value={'status':'skipped'})):
            response=self.client.post('/api/ask-combined',data={**self.form,'question':'本案有多少份文件？',
                                      'sources':'files,knowledge','focus_case_id':701})
        self.assertEqual(response.status_code,200)
        self.assertIn('180', response.json()['answer'])
        self.call.assert_not_awaited()

    def test_full_combined_collects_each_batch_reference_without_an_extra_summary_call(self):
        from backend.case_folder_agent import combined_rows
        from backend import ai_context
        import re
        async def analyze(model,messages):
            content=messages[1]['content']
            self.assertIn('【完整分批阅读',content)
            number=re.search(r'\[FILE:(\d+)\] 《',content)[1]
            return f'原文[FILE:{number}]','',model
        rows=[dict(relative_path=f'{i:03}.txt', display_name=f'{i:03}.txt', chunk_index=0,
                   locator='位置',chunk_text='匿名条款。'*52,folder_mode='full') for i in range(80)]
        scope={'file_reading':{'mode':'full'},'instructions':'按原文回答','trace':[]}
        call=AsyncMock(side_effect=analyze)
        with patch.object(ai_context,'model_budget',return_value=16000):
            selected,_=asyncio.run(combined_rows(scope,'核实变更','m',rows,4000,call,None))
        self.assertGreater(len(selected),1)
        self.assertEqual(len(selected),call.await_count)
        self.assertTrue(all(r['chunk_text'].startswith('匿名条款') for r in selected))
