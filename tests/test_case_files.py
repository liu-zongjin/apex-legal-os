import errno
import plistlib
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from backend.case_files import (
    PARSER_VERSION,
    _cached_index,
    _chunks,
    _copy_destination,
    _directory_items,
    _ensure_schema,
    _expand_ai_paths,
    _finder_tags_for_path,
    _finder_tag_targets,
    _finder_tag_values_for_color,
    _apply_finder_tag_values,
    _set_finder_info_color,
    _write_finder_tag_values,
    _located_chunks,
    _parse_finder_tags,
    _resolve_inside,
    _rewrite_index_paths,
    _safe_relative,
    _score_chunks,
    _budgeted_file_chunks,
    _store_index,
)


class CaseFilesTests(unittest.TestCase):
    def test_citation_page_reports_invalid_pdf(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from backend import case_files

        path = self.root / '损坏的原件.pdf'
        path.write_bytes(b'not a PDF')
        app = FastAPI()
        case_files.register_case_file_routes(app, self.get_db, self.root, parse_file=None, call_ai=None)
        with patch.object(case_files, '_bound_root', return_value=self.root), TestClient(app) as client:
            response = client.post('/api/case-manager/cases/1/local-files/citation-page',
                                   json={'path': path.name, 'page': 1, 'quote': '合同约定支付工程款'})
        self.assertEqual(response.status_code, 422)
        self.assertIn('无法读取 PDF', response.json()['detail'])

    def test_citation_page_locates_scanned_original_without_changing_it(self):
        import io
        import fitz
        from PIL import Image
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from backend import case_files

        image = io.BytesIO()
        Image.new('RGB', (100, 100), 'white').save(image, 'PNG')
        path = self.root / '匿名扫描.pdf'
        with fitz.open() as pdf:
            page = pdf.new_page()
            page.insert_image(page.rect, stream=image.getvalue())
            pdf.save(path)
        original = path.read_bytes()
        app = FastAPI()
        case_files.register_case_file_routes(app, self.get_db, self.root, parse_file=None, call_ai=None)
        with patch.object(case_files, '_bound_root', return_value=self.root), \
             patch('backend.case_source_preview._local_ocr_lines', return_value=[
                 {'text': '合同约定支付工程款', 'rect': (20, 30, 220, 50)}]) as local:
            with TestClient(app) as client:
                response = client.post('/api/case-manager/cases/1/local-files/citation-page',
                                       json={'path': path.name, 'page': 1, 'quote': '合同约定支付工程款'})
                repeated = client.post('/api/case-manager/cases/1/local-files/citation-page',
                                       json={'path': path.name, 'page': 1, 'quote': '合同约定支付工程款'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers['X-Stella-Citation-Status'], 'local_ocr')
        self.assertEqual(response.headers['X-Stella-Citation-Page'], '1')
        self.assertTrue(response.content.startswith(b'\x89PNG'))
        self.assertEqual(repeated.content, response.content)
        self.assertEqual(path.read_bytes(), original)
        local.assert_called_once()
        with patch.object(case_files, '_bound_root', return_value=self.root), TestClient(app) as client:
            invalid = client.post('/api/case-manager/cases/1/local-files/citation-page',
                                  json={'path': path.name, 'page': 0, 'quote': '合同约定支付工程款'})
            self.assertEqual(invalid.status_code, 422)
            def changed(*_args, **_kwargs):
                path.write_bytes(original + b'changed')
                return [{'text': '双方另有付款约定', 'rect': (20, 30, 220, 50)}]
            with patch('backend.case_source_preview._local_ocr_lines', side_effect=changed):
                response = client.post('/api/case-manager/cases/1/local-files/citation-page',
                                       json={'path': path.name, 'page': 1, 'quote': '双方另有付款约定'})
            self.assertEqual(response.status_code, 409)

    def test_text_only_pdf_citation_returns_original_page_without_ocr_or_cross_page_search(self):
        import fitz
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from backend import case_files

        path = self.root / '匿名原件.pdf'
        quote = 'The contract requires payment.'
        with fitz.open() as pdf:
            pdf.new_page().insert_text((36, 48), quote)
            pdf.new_page()
            pdf.save(path)
        before = path.read_bytes()
        app = FastAPI()
        case_files.register_case_file_routes(app, self.get_db, self.root, parse_file=None, call_ai=None)
        endpoint = '/api/case-manager/cases/1/local-files/citation-page'
        request = {'path': path.name, 'quote': quote, 'text_only': True}
        with patch.object(case_files, '_bound_root', return_value=self.root), \
             patch('backend.case_source_preview._local_ocr_lines', side_effect=AssertionError('no OCR')), \
             TestClient(app) as client:
            untouched = client.post(endpoint, json={**request, 'page': 2})
            located = client.post(endpoint, json={**request, 'page': 1})
            preview = client.post(endpoint, json={**request, 'page': 8, 'quote': ''})
        self.assertEqual(untouched.status_code, 200)
        self.assertEqual(untouched.headers['X-Stella-Citation-Page'], '2')
        self.assertEqual(untouched.headers['X-Stella-Citation-Status'], 'not_found')
        self.assertNotIn('X-Stella-Citation-Y', untouched.headers)
        self.assertTrue(untouched.content.startswith(b'\x89PNG'))
        self.assertEqual(located.headers['X-Stella-Citation-Status'], 'exact_text')
        self.assertIn('X-Stella-Citation-Y', located.headers)
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.headers['X-Stella-Citation-Page'], '1')
        self.assertEqual(path.read_bytes(), before)

    def test_default_vision_model_stages_both_uploaded_and_bound_images_without_ocr(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from unittest.mock import Mock
        from backend import case_files
        from backend.case_automation import ensure_case_automation_schema

        ensure_case_automation_schema(self.get_db)
        source = self.root / '匿名附件.png'
        source.write_bytes(b'visual fixture staged for the selected model')
        parser = Mock(side_effect=AssertionError('vision input must bypass the OCR parser'))
        app = FastAPI()
        case_files.register_case_file_routes(app, self.get_db, self.root, parse_file=parser, call_ai=None)
        with patch.object(case_files, '_AI_ATTACHMENT_ROOT', self.root / 'vision-sessions'), \
             patch.object(case_files, '_bound_root', return_value=self.root), \
             patch('backend.ai_config.effective_default_model', return_value='deepseek-flash'), TestClient(app) as client:
            uploaded = client.post('/api/ai-ask/local-files/prepare',
                                   files={'files': (source.name, source.read_bytes(), 'image/png')},
                                   data={'allow_cloud_ocr': 'true'})
            prepared = client.post('/api/case-manager/cases/1/local-files/ai/prepare',
                                   json={'paths': [source.name], 'allow_cloud_ocr': True})
            self.assertEqual(uploaded.status_code, 200, uploaded.text)
            session = case_files._attachment_session(uploaded.json()['session_id'])
            self.assertTrue(case_files._attachment_manifest(session)[0]['vision'])
            self.assertEqual(prepared.status_code, 200, prepared.text)
            self.assertTrue(prepared.json()['items'][0]['vision'])
            self.assertEqual(prepared.json()['consent_required'], [])
        parser.assert_not_called()

    def test_file_ask_uses_injected_planning_without_the_main_module(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from unittest.mock import AsyncMock
        from backend import ask_context, case_files, user_memory

        with self.get_db() as conn:
            user_memory.add_schema(conn)
        plan = {'status': 'ready', 'tasks': ['合同期限', '付款条件'], 'uncertainties': []}
        plan_call = AsyncMock(return_value=plan)
        review_call = AsyncMock(return_value={'status': 'reviewed', 'items': [
            {'task': '合同期限', 'status': 'addressed'}, {'task': '付款条件', 'status': 'missing'},
        ]})
        completion_states = []

        async def answer(model, messages):
            completion_states.append(ask_context.DEFER_COMPLETION.get())
            return '合同期限已核对。', '', model

        app = FastAPI()
        events = []
        case_files.register_case_file_routes(
            app, self.get_db, self.root, parse_file=lambda path, consent: {'content': path.read_text()},
            call_ai=answer, plan_intent=plan_call, review_intent=review_call,
            needs_intent=lambda question: True,
            progress_event=lambda request_id, stage, message, **kwargs: events.append(stage),
        )
        with patch.object(case_files, '_AI_ATTACHMENT_ROOT', self.root / 'sessions'), \
             patch.dict('sys.modules', {'backend.main': None}):
            client = TestClient(app)
            prepared = client.post('/api/ai-ask/local-files/prepare',
                                   files=[('files', ('a.txt', '匿名合同材料'.encode(), 'text/plain'))])
            self.assertEqual(prepared.status_code, 200, prepared.text)
            response = client.post('/api/ai-ask/local-files/ask', data={
                'question': '比较合同期限并说明付款条件', 'model': 'deepseek-flash',
                'session_id': prepared.json()['session_id'], 'request_id': 'fixture_file_boundary',
            })
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result['task_understanding'], plan)
        self.assertEqual(result['task_coverage_review']['items'][1]['status'], 'missing')
        self.assertTrue(any('付款条件' in warning for warning in result['warnings']))
        self.assertEqual(completion_states, [True])
        self.assertEqual(plan_call.await_args.args[3], set())
        self.assertEqual(review_call.await_count, 1)
        question = '1. 合同期限\n2. 付款条件'
        with patch.object(case_files, '_AI_ATTACHMENT_ROOT', self.root / 'sessions'):
            response = client.post('/api/ai-ask/local-files/ask', data={
                'question': question, 'model': 'deepseek-flash', 'session_id': prepared.json()['session_id']})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['task_understanding'], plan)
        self.assertEqual(plan_call.await_count, 1)
        self.assertEqual(review_call.await_count, 2)
        self.assertEqual(review_call.await_args.args[0], question)
        self.assertIn('coverage_review', events)

    def test_case_citation_preview_uses_bound_file_and_word_paragraphs(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from docx import Document
        from backend import case_files
        document = Document()
        document.add_paragraph('第一段匿名材料')
        document.add_paragraph('第二段需要核对的内容')
        document.add_table(rows=1, cols=1).cell(0, 0).text = '匿名表格原句'
        document.save(self.root / '材料.docx')
        app = FastAPI()
        case_files.register_case_file_routes(app, self.get_db, self.root, parse_file=None, call_ai=None)
        with patch.object(case_files, '_bound_root', return_value=self.root):
            client = TestClient(app)
            response = client.post('/api/case-manager/cases/1/local-files/citation-preview', json={'path': '材料.docx'})
            invalid = client.post('/api/case-manager/cases/1/local-files/citation-preview', json={'path': '../材料.docx'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['paragraphs'][1], {'number': 2, 'text': '第二段需要核对的内容'})
        self.assertTrue(any(block['location'] == '第1表第1行' and block['text'] == '匿名表格原句'
                            for block in response.json()['blocks']))
        self.assertNotEqual(invalid.status_code, 200)

    def test_word_citation_targets_the_current_field_and_preserves_old_excerpt_boundaries(self):
        from bs4 import BeautifulSoup
        from docx import Document
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from backend import case_files
        from backend.file_text import read_docx

        path = self.root / '要素式文书.docx'
        doc = Document()
        doc.add_paragraph('民事文书')
        doc.add_paragraph('<script>原文内的标签</script>')
        table = doc.add_table(rows=5, cols=2)
        table.cell(0, 0).merge(table.cell(0, 1)).text = '诉讼请求'
        for row, (label, value) in zip(table.rows[1:], [
            ('合同价款', '85,600元'), ('其他事项', '其他选项□ ' * 73),
            ('是否主张诉讼费用', '是\n否□'), ('标的总额', '85,600元'),
        ]):
            row.cells[0].text, row.cells[1].text = label, value
        doc.add_paragraph('具状人签字')
        doc.add_paragraph('日期')
        doc.save(path)
        text = read_docx(path)
        old = text[text.index('合同价款'):][:400]
        self.assertNotIn('标的总额', old)
        app = FastAPI()
        case_files.register_case_file_routes(app, self.get_db, self.root, parse_file=None, call_ai=None)
        api = '/api/case-manager/cases/1/local-files/citation-preview'
        payload = {'path': path.name, 'quote': '合同价款\t85,600元', 'citation_span_version': 2,
                   'word_quotes': ['标的总额\t85,600元'], 'claim': '“标的总额”栏为85600元'}
        with patch.object(case_files, '_bound_root', return_value=self.root), TestClient(app) as client:
            def check(**changes):
                response = client.post(api, json={**payload, **changes})
                self.assertEqual(response.status_code, 200, response.text[:160])
                return response.json()

            result = check()
            self.assertEqual((result['match_status'], result['location']), ('exact', 'Word 第1表第5行'))
            html = BeautifulSoup(result['word_html'], 'html.parser')
            self.assertEqual([el.get_text() for el in html.select('mark')], ['标的总额', '85,600元'])
            self.assertEqual(len(html.select('tr')), 5)
            self.assertEqual(html.select_one('td')['colspan'], '2')
            self.assertFalse(html.select('script'))
            self.assertIn('<script>原文内的标签</script>', html.get_text())
            self.assertLess(html.get_text().index('标的总额'), html.get_text().index('具状人签字'))
            self.assertEqual(check(claim='合同价款85600元')['location'], 'Word 第1表第2行')
            related = check(quote=old, citation_span_version=1, word_quotes=[])
            self.assertEqual((related['match_status'], related['location']), ('related', 'Word 第1表第5行'))
            self.assertFalse(related['matched_quote'])
            mismatch = check(quote=old, citation_span_version=1, claim='标的总额为185600元')
            self.assertEqual(mismatch['match_status'], 'excerpt')
            self.assertNotIn('第5行', mismatch['location'])
            repeated = check(quote='85600元', word_quotes=[], claim='')
            self.assertEqual(repeated['match_status'], 'ambiguous')
            self.assertNotIn('<mark>', repeated['word_html'])
            changed = check(quote=old[:100] + '后文已改动', citation_span_version=1)
            self.assertEqual(changed['match_status'], 'missing')
            self.assertNotIn('<mark>', changed['word_html'])
            self.assertEqual(client.post(api, json={**payload, 'path': '../材料.docx'}).status_code, 400)
            self.assertEqual(client.post(api, json={**payload, 'word_quotes': ['x']*6}).status_code, 422)

    def test_word_symbol_checkboxes_survive_extraction_and_legacy_location(self):
        from docx import Document
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from backend.case_source_preview import WordPreview
        from backend.file_text import read_docx

        path = self.root / '费用.docx'
        doc = Document()
        table = doc.add_table(rows=3, cols=2)
        for row, (label, font, code) in zip(table.rows, [
            ('是否主张诉讼费用', 'Wingdings 2', '0052'),
            ('是否主张鉴定费用', 'wingdings 2', 'f052'),
            ('是否主张保全费用', 'Symbol', '0052'),
        ]):
            row.cells[0].text = label
            p = row.cells[1].paragraphs[0]
            symbol = OxmlElement('w:sym')
            symbol.set(qn('w:font'), font)
            symbol.set(qn('w:char'), code)
            p.add_run('是')._r.append(symbol)
            p.add_run('\n否□')
        doc.add_paragraph('是否主张其他费用 是☑ 否□')
        doc.save(path)
        text = read_docx(path)
        self.assertEqual(text.count('☑'), 3)
        self.assertIn('是否主张保全费用\t是\n否□', text)
        word = WordPreview(path)
        quote = '是否主张诉讼费用\t是☑\n否□'
        self.assertIn(quote, text)
        current = word.ask_preview(quote, '“是否主张诉讼费用”栏勾选“是”', 2, [])
        self.assertEqual(current['match_status'], 'exact')
        self.assertIn('<mark>是☑\n否□</mark>', current['word_html'])
        legacy = text.replace('☑', '', 2)
        old = word.ask_preview(legacy, '“是否主张鉴定费用”栏', 1, [])
        self.assertEqual((old['match_status'], old['location']), ('excerpt', 'Word 第1表第2行'))
        self.assertIn('<mark>是☑\n否□</mark>', old['word_html'])
        self.assertEqual(word.ask_preview(quote.replace('☑', ''), '', 2, [])['match_status'], 'missing')
        self.assertEqual(word.ask_preview('是否主张其他费用 是 否□', '', 1, [])['match_status'], 'missing')

    def test_file_evidence_budget_preserves_each_file_and_original_spans(self):
        from backend import ai_context
        rows=[{'relative_path':f'{i}.txt','display_name':f'{i}.txt','chunk_index':0,'locator':'第1页',
               'chunk_text':''.join(f'匿名合同明细项目{j}金额{i+j}元。' for j in range(1000))} for i in range(3)]
        selected,partial=_budgeted_file_chunks('合同金额是多少',rows,'fixture','')
        self.assertEqual({row['relative_path'] for row in selected},{row['relative_path'] for row in rows})
        self.assertTrue(partial)
        originals={row['relative_path']:row['chunk_text'] for row in rows}
        self.assertTrue(all(row['chunk_text'] in originals[row['relative_path']] for row in selected))
        self.assertLessEqual(sum(ai_context.tokens(row['chunk_text'])+200 for row in selected),14000)
        token=ai_context.CURRENT.set({'budget':24000,'items':[]})
        try:
            ai_context.guard_messages([{'role':'user','content':'\n'.join(row['chunk_text'] for row in selected)}],8000)
        finally:ai_context.CURRENT.reset(token)

    def test_file_budget_cannot_silently_omit_a_selected_file(self):
        from backend import ai_context
        rows=[{'relative_path':str(i),'display_name':str(i),'chunk_index':0,'locator':'第1页','chunk_text':'合同内容。'*100} for i in range(8)]
        token=ai_context.CURRENT.set({'budget':12000})
        try:
            with self.assertRaises(HTTPException) as caught:
                _budgeted_file_chunks('合同内容',rows,'fixture','')
        finally:ai_context.CURRENT.reset(token)
        self.assertEqual(caught.exception.status_code,413)
        self.assertIn('每个文件',caught.exception.detail)

    def test_complete_documents_are_not_limited_to_eighteen_short_spans(self):
        rows = [{'relative_path':str(i), 'display_name':f'材料{i}.txt',
                 'chunk_index':j, 'locator':f'段{j}',
                 'chunk_text':f'第{j}部分：' + '这是完整的原始材料内容。'*20}
                for i in range(2) for j in range(12)]
        selected, partial = _budgeted_file_chunks('总结两份材料', rows, 'deepseek-flash', '')
        self.assertFalse(partial)
        self.assertEqual(len(selected), 24)
        self.assertEqual(selected, rows)

    def test_generic_review_reaches_end_of_unstructured_documents(self):
        rows = [{'relative_path':str(i), 'display_name':f'材料{i}.txt',
                 'chunk_index':j, 'locator':f'段{j}',
                 'chunk_text':f'原始记录{j}：' + '设备运行正常，等待下一次检查。'*60 +
                              ('不得投入运行，最终检验未通过。' if j == 29 else '')}
                for i in range(2) for j in range(30)]
        selected, partial = _budgeted_file_chunks('总结这些材料', rows, 'fixture', '')
        self.assertTrue(partial)
        for i in range(2):
            text = ''.join(r['chunk_text'] for r in selected if r['relative_path'] == str(i))
            self.assertIn('最终检验未通过', text)

    def test_specific_question_preserves_late_numbers_and_negation(self):
        rows = [{'relative_path':'report', 'display_name':'运行报告.md',
                 'chunk_index':i, 'locator':f'段{i}',
                 'chunk_text': ('日常记录。'*150 if i != 23 else
                               '## Zeta接口\nZeta接口阈值为0.007，不得超过0.009；仅在离线模式适用。')}
                for i in range(30)]
        selected, partial = _budgeted_file_chunks('Zeta接口阈值及适用条件是什么', rows, 'fixture', '')
        self.assertTrue(partial)
        self.assertIn('Zeta接口阈值为0.007，不得超过0.009；仅在离线模式适用。',
                      ''.join(r['chunk_text'] for r in selected))
        self.assertTrue(all(r['chunk_text'] in rows[r['chunk_index']//100000]['chunk_text'] for r in selected))

    def test_generic_structures_and_table_rows_remain_verbatim(self):
        from backend.case_files import _file_coverage
        rows = [{'relative_path':'report', 'display_name':'采购报告.csv',
                 'chunk_index':i, 'locator':'工作表：成本',
                 'chunk_text': ('日常采购记录。'*200 if i != 20 else
                               '三、退款条件\n项目,金额,条件\n退款,783.25,未验收时不可退款\n')}
                for i in range(30)]
        selected, partial = _budgeted_file_chunks('退款金额和条件', rows, 'fixture', '')
        self.assertIn('退款,783.25,未验收时不可退款', ''.join(r['chunk_text'] for r in selected))
        self.assertIn('未提供部分不等于原文件缺失', _file_coverage(rows, selected, partial))
        self.assertTrue(all('字符' in r['locator'] for r in selected))

    def test_model_budget_and_skill_reduce_available_file_space(self):
        from backend import ai_context
        rows = [{'relative_path':'a', 'display_name':'a.txt', 'chunk_index':i,
                 'locator':str(i), 'chunk_text':'记录：abcdef0123456789。'*50} for i in range(40)]
        large, _ = _budgeted_file_chunks('分析材料', rows, 'deepseek-flash', '')
        token = ai_context.CURRENT.set({'budget':24000})
        try:
            small, _ = _budgeted_file_chunks('分析材料', rows, 'deepseek-flash', '规则'*500)
        finally:
            ai_context.CURRENT.reset(token)
        self.assertLess(sum(len(r['chunk_text']) for r in small), sum(len(r['chunk_text']) for r in large))

    def test_file_research_splits_fullwidth_issue_headings(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from backend import case_files, user_memory
        with self.get_db() as conn:
            user_memory.add_schema(conn)
        queries = []
        fail_first = [False]
        async def search(question, model):
            queries.append(question)
            if fail_first[0] and len(queries) == 1:
                raise RuntimeError('fixture unavailable')
            return {'answer': '已检索。'}
        async def web(question, **kwargs):
            return '', [], ''
        app = FastAPI()
        case_files.register_case_file_routes(app, self.get_db, self.root,
            parse_file=lambda path, consent: {'content': path.read_text()},
            call_ai=lambda model, messages: ('结果。', '', model), authoritative_answer=search)
        content = ('商品房预售合同纠纷\n第一类　交付后解除合同\n匿名案例。\n'
                   '第二类　解除权期间届满\n匿名案例。\n第三类　合同目的已经实现\n匿名案例。')
        with patch.object(case_files, '_AI_ATTACHMENT_ROOT', self.root/'sessions'), \
             patch.object(case_files, '_general_web_context', web):
            client = TestClient(app)
            prepared = client.post('/api/ai-ask/local-files/prepare', files=[('files', ('a.txt', content.encode(), 'text/plain'))])
            result = client.post('/api/ai-ask/local-files/ask', data={'question': '全网检索报告中三类案例',
                'model': 'deepseek-flash', 'session_id': prepared.json()['session_id']})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(len(queries), 3)
        self.assertTrue(all('商品房预售合同纠纷' in q for q in queries))
        self.assertTrue(all('报告' not in q for q in queries))
        self.assertIn('解除权期间届满', queries[1])
        queries.clear()
        fail_first[0] = True
        with patch.object(case_files, '_AI_ATTACHMENT_ROOT', self.root/'sessions'), \
             patch.object(case_files, '_general_web_context', web):
            result = client.post('/api/ai-ask/local-files/ask', data={'question': '全网检索报告中三类案例',
                'model': 'deepseek-flash', 'session_id': prepared.json()['session_id']})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(len(queries), 3)
        self.assertTrue(any('第 1 类权威法律来源检索未完成' in w for w in result.json()['warnings']))
        queries.clear()
        fail_first[0] = False
        with patch.object(case_files, '_AI_ATTACHMENT_ROOT', self.root/'sessions'), \
             patch.object(case_files, '_general_web_context', web):
            result = client.post('/api/ai-ask/local-files/ask', data={'question': '检索业主维修责任案例',
                'model': 'deepseek-flash', 'session_id': prepared.json()['session_id']})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(len(queries), 1)
        self.assertIn('业主维修责任', queries[0])

    def test_file_qa_returns_generated_word_ready_artifact(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from backend import case_files, user_memory
        with self.get_db() as conn:
            user_memory.add_schema(conn)
        received = []
        output = ['已生成。\n```md filename="分析.md"\n# 分析\n\n这是完整正文。\n```']
        async def call(model, messages):
            received.append(messages)
            return output[0], '', model
        app = FastAPI()
        case_files.register_case_file_routes(app, self.get_db, self.root,
            parse_file=lambda path, consent: {'content': path.read_text()}, call_ai=call)
        with patch.object(case_files, '_AI_ATTACHMENT_ROOT', self.root/'sessions'):
            client = TestClient(app)
            prepared = client.post('/api/ai-ask/local-files/prepare', files=[('files', ('a.txt', '匿名材料'.encode(), 'text/plain'))])
            response = client.post('/api/ai-ask/local-files/ask', data={
                'question': '生成Word文件', 'model': 'deepseek-flash', 'session_id': prepared.json()['session_id']})
            output[0] = '# 文件正文\n\n这是模型直接返回的完整正文。'
            unfenced = client.post('/api/ai-ask/local-files/ask', data={
                'question': '生成Word文件', 'model': 'deepseek-flash', 'session_id': prepared.json()['session_id']})
        self.assertEqual(unfenced.status_code, 200, unfenced.text)
        self.assertEqual(unfenced.json()['artifacts'][0]['content'].strip(), output[0])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('Word 请求', received[-1][0]['content'])
        self.assertEqual(response.json()['artifacts'][0]['filename'], '分析.md')
        self.assertIn('这是完整正文', response.json()['artifacts'][0]['content'])

    def test_explicit_files_check_literal_conflicts_in_chat_and_document(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from backend import case_files, user_memory
        from backend.case_automation import ensure_case_automation_schema

        ensure_case_automation_schema(self.get_db)
        with self.get_db() as conn:
            user_memory.add_schema(conn)
        text = '合同总价：100万元。签订日期：2025-05-03。'
        (self.root/'a.txt').write_text(text)
        reply = '合同载明合同总价为120万元[FILE:1]。材料记载签订日期为2025年5月4日[FILE:1]。另见[FILE:99]。'
        app = FastAPI()
        case_files.register_case_file_routes(app, self.get_db, self.root,
            parse_file=lambda path, consent: {'content': path.read_text()},
            call_ai=lambda model, messages: (reply, '', model))
        request = {'question': '请生成 Word 文档，列明合同总价和签订日期。', 'model': 'deepseek-flash'}
        with patch.object(case_files, '_AI_ATTACHMENT_ROOT', self.root/'sessions'), \
             patch.object(case_files, '_bound_root', return_value=self.root), TestClient(app) as client:
            session = client.post('/api/ai-ask/local-files/prepare',
                                  files=[('files', ('a.txt', text.encode(), 'text/plain'))]).json()['session_id']
            for url, selectors in [('/api/ai-ask/local-files/ask', {'session_id':session}),
                                   ('/api/case-manager/cases/1/local-files/ask', {'paths':'["a.txt"]'})]:
                response = client.post(url, data={**request, **selectors})
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()
                report, = result['artifacts']
                self.assertNotIn('[FILE:99]', result['answer'])
                self.assertEqual([c['id'] for c in result['cited_sources']], ['file-1'])
                for value in ('100万元', '120万元', '2025-05-03', '2025年5月4日', '无法定位'):
                    self.assertIn(value, ''.join(result['warnings']))
                    self.assertIn(value, report['content'])

    def test_literal_check_only_reads_the_directly_cited_native_chunk(self):
        from backend.case_files import _audit_folder_answer
        class Unread(dict):
            def __getitem__(self, key):
                raise AssertionError(key)
            def get(self, key, default=None):
                if key == 'chunk_text':
                    raise AssertionError(key)
                return super().get(key, default)
        row = {'chunk_text':'合同总价：100万元。'}
        answer = '（2025）甲民终12号。合同载明合同总价为120万元[FILE:2]。'
        def check(q, **changes):
            return _audit_folder_answer(answer, [Unread(), {**row, **changes}], q, cited_only=True)
        clean, notes = check('总结')
        self.assertEqual(clean, answer)
        self.assertEqual(len(notes), 1)
        self.assertIn('100万元', notes[0])
        self.assertEqual(check('核对120万元'), (answer, []))
        for flag in ({'ocr':True}, {'vision':True}, {'unverified_text':True}, {'chunk_index':-1},
                     {'_file_index':1}, {'chunk_text':'合同总价：100万元。合同总价：90万元。'}):
            self.assertEqual(check('总结', **flag), (answer, []))
        example = '~~~python\n[FILE:99]\n~~~'
        self.assertEqual(_audit_folder_answer(example, [row], '总结', cited_only=True), (example, []))

    def test_both_question_routes_deliver_complete_generic_materials(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from backend import case_files, user_memory
        from backend.case_automation import ensure_case_automation_schema
        import json
        ensure_case_automation_schema(self.get_db)
        with self.get_db() as conn:
            user_memory.add_schema(conn)
        captured = []
        def call(model, messages):
            captured.append(messages)
            return '材料说明见 [FILE:1] 和 [FILE:2]。', '', 'fixture'
        app = FastAPI()
        supplemental = {'answer':'额外资料。'*20000,
                        'external_sources':[{'id':'external-large', 'title':'未采用的额外资料'}]}
        case_files.register_case_file_routes(app, self.get_db, self.root,
            parse_file=lambda path, consent: {'content':path.read_text()}, call_ai=call,
            authoritative_answer=lambda question, model:supplemental)
        root = self.root.resolve()
        source = '项目说明。\n' + '采购金额为123.45元，不得提前退款。\n'*90 + '\n最终复核：仅在验收失败后退款。'
        with patch.object(case_files, '_AI_ATTACHMENT_ROOT', root/'sessions'), \
             patch.object(case_files, '_bound_root', return_value=root):
            client = TestClient(app)
            prepared = client.post('/api/ai-ask/local-files/prepare', files=[
                ('files', (name, source.encode(), 'text/plain')) for name in ('a.txt', 'b.txt')])
            self.assertEqual(prepared.status_code, 200, prepared.text)
            answer = client.post('/api/ai-ask/local-files/ask', data={
                'question':'总结两份材料', 'model':'deepseek-flash', 'session_id':prepared.json()['session_id']})
            self.assertEqual(answer.status_code, 200, answer.text)
            self.assertEqual(captured[-1][1]['content'].count('最终复核：仅在验收失败后退款。'), 2)
            self.assertIn('已提供全部提取文本', captured[-1][1]['content'])
            self.assertEqual(answer.json()['warnings'], [])
            for name in ('a.txt', 'b.txt'):
                (root/name).write_text(source)
            answer = client.post('/api/case-manager/cases/1/local-files/ask', data={
                'question':'总结两份材料', 'model':'deepseek-flash', 'paths':json.dumps(['a.txt', 'b.txt'])})
            self.assertEqual(answer.status_code, 200, answer.text)
            self.assertEqual(captured[-1][1]['content'].count('最终复核：仅在验收失败后退款。'), 2)
            self.assertEqual(answer.json()['warnings'], [])
            self.assertIn('片段引用编号', captured[-1][0]['content'])
            from unittest.mock import AsyncMock
            from backend.case_files import _file_input_remaining
            with patch.object(case_files, '_general_web_context', AsyncMock(return_value=(
                    '超预算网页。'*30000, [{'id':'web-large','title':'未采用网页'}], ''))):
                answer = client.post('/api/case-manager/cases/1/local-files/ask', data={
                    'question':'总结两份材料', 'model':'deepseek-flash',
                    'paths':json.dumps(['a.txt','b.txt']), 'include_authoritative':'true', 'include_public_web':'true'})
            self.assertEqual(answer.status_code, 200, answer.text)
            self.assertGreaterEqual(_file_input_remaining(captured[-1], 'deepseek-flash'), 0)
            self.assertEqual(len(answer.json()['external_sources']), 2)
            self.assertIn('额外资料', captured[-1][1]['content'])
            self.assertTrue(answer.json()['file_reading']['complete'])
            self.assertEqual(captured[-1][1]['content'].count('最终复核：仅在验收失败后退款。'), 2)
            supplemental['answer'] = '可用的补充资料。'
            supplemental['external_sources'] = [{'id':'external-small','title':'补充依据'}]
            with patch.object(case_files, '_general_web_context', AsyncMock(return_value=(
                    '可用网页资料 [WEB:1]', [{'id':'web-small','title':'网页依据'}], ''))):
                answer = client.post('/api/case-manager/cases/1/local-files/ask', data={
                    'question':'总结两份材料', 'model':'deepseek-flash',
                    'paths':json.dumps(['a.txt','b.txt']), 'include_authoritative':'true', 'include_public_web':'true'})
            self.assertEqual(answer.status_code, 200, answer.text)
            self.assertIn('可用的补充资料', captured[-1][1]['content'])
            self.assertIn('可用网页资料', captured[-1][1]['content'])
            self.assertEqual(len(answer.json()['external_sources']), 2)

    def test_match_keeps_qualification_across_old_span_boundary(self):
        text = 'x'*970 + 'Zeta threshold is 0.007; ' + 'Qualification: not applicable in online mode.\n' + 'ordinary observations. '*3000
        rows = [{'relative_path':'a', 'display_name':'data.txt', 'chunk_index':0,
                 'locator':'原文', 'chunk_text':text}]
        selected, partial = _budgeted_file_chunks('Zeta threshold', rows, 'fixture', '')
        self.assertTrue(partial)
        matching = [r for r in selected if 'Zeta threshold' in r['chunk_text']]
        self.assertTrue(matching)
        self.assertTrue(all('Qualification: not applicable in online mode.' in r['chunk_text'] for r in matching))
        import re
        for row in selected:
            start, end = map(int, re.search(r'字符 (\d+)–(\d+)', row['locator']).groups())
            self.assertEqual(row['chunk_text'], text[start-1:end])

    def test_inherited_heading_remains_visible_in_retrieved_evidence(self):
        rows = [{'relative_path':'a', 'display_name':'report.txt', 'chunk_index':0,
                 'locator':'原文', 'chunk_text':'## Zeta Dataset\n'+'ordinary records. '*400},
                {'relative_path':'a', 'display_name':'report.txt', 'chunk_index':1,
                 'locator':'原文', 'chunk_text':'filler '*30000+'Voltage limit is 783.25; offline only.'}]
        selected, partial = _budgeted_file_chunks('Voltage limit', rows, 'fixture', '')
        matching = [r for r in selected if 'Voltage limit is 783.25' in r['chunk_text']]
        self.assertTrue(partial)
        self.assertTrue(matching)
        self.assertTrue(all('章节：## Zeta Dataset' in r['locator'] for r in matching))

    def test_uncited_and_invalid_citations_are_not_invented(self):
        from backend.case_files import _audit_folder_answer, _referenced_file_indexes, _file_question_messages
        rows = [{'relative_path':path, 'display_name':'same.txt', 'chunk_index':i,
                 'locator':'原文', 'chunk_text':'原始资料。'} for path, i in [('a',0),('a',1),('b',0)]]
        self.assertEqual(_referenced_file_indexes('无引用标记', rows), set())
        self.assertEqual(_referenced_file_indexes('[FILE:999]', rows), set())
        self.assertEqual(_referenced_file_indexes('[FILE:2]', rows), {2})
        examples = '\n~~~\n\\[FILE:1\\]\n~~~\n' + '`' + r'\[FILE:3\]' + '`'
        checked, _ = _audit_folder_answer(r'依据：\[FILE:2\] 记载。无效编号 \[FILE:99\]' + examples, rows)
        self.assertEqual(checked, r'依据：[FILE:2] 记载。无效编号 \[FILE:99\]' + examples)
        self.assertEqual(_referenced_file_indexes(checked, rows), {2})
        prompt = _file_question_messages('比较文件', rows, rows, False, '')[1]['content']
        self.assertIn('来源：a', prompt)
        self.assertIn('来源：b', prompt)

    def test_rendered_prompts_fit_request_and_skill_budgets(self):
        from backend import ai_context, case_files
        for budget in (12000,24000,64000):
            for filename_size in (5,160):
                rows = [{'relative_path':f'folder{i}/'+('字'*filename_size)+'.txt',
                         'display_name':('字'*filename_size)+'.txt', 'chunk_index':0,
                         'locator':'原始位置', 'chunk_text':'测量数值为0.007，不得超过上限。'*700}
                        for i in range(2)]
                skill = '审阅要求。'*100
                token = ai_context.CURRENT.set({'budget':budget})
                try:
                    with self.subTest(budget=budget, filename_size=filename_size):
                        try:
                            selected, partial = _budgeted_file_chunks('分析资料', rows, 'deepseek-flash', skill)
                        except HTTPException as exc:
                            self.assertEqual(exc.status_code, 413)
                            continue
                        messages = case_files._file_question_messages('分析资料', rows, selected, partial, skill)
                        self.assertGreaterEqual(case_files._file_input_remaining(messages, 'deepseek-flash'), 0)
                finally:
                    ai_context.CURRENT.reset(token)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()
        self.database = self.root / "case-files.db"

        def get_db():
            connection = sqlite3.connect(self.database)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            return connection

        self.get_db = get_db
        with self.get_db() as connection:
            connection.execute("CREATE TABLE case_manager_cases(id INTEGER PRIMARY KEY,title TEXT)")
            connection.execute("INSERT INTO case_manager_cases(id,title) VALUES (1,'测试案件')")
            connection.commit()
        _ensure_schema(self.get_db)

    def tearDown(self):
        self.temporary.cleanup()

    def test_relative_path_rejects_escape_and_absolute_paths(self):
        for value in ("../outside", "/tmp/outside", "folder/../outside", "folder//file"):
            with self.assertRaises(HTTPException):
                _safe_relative(value)

    def test_symlink_cannot_escape_bound_root(self):
        outside = self.root.parent / f"{self.root.name}-outside"
        outside.mkdir(exist_ok=True)
        try:
            link = self.root / "outside-link"
            link.symlink_to(outside, target_is_directory=True)
            with self.assertRaises(HTTPException):
                _resolve_inside(self.root, "outside-link")
        finally:
            outside.rmdir()

    def test_directory_listing_does_not_calculate_folder_size(self):
        folder = self.root / "资料"
        folder.mkdir()
        (folder / "large.bin").write_bytes(b"x" * 10000)
        (self.root / "说明.txt").write_text("案件说明", encoding="utf-8")
        items = _directory_items(self.root, self.root, show_hidden=False)
        by_name = {item["name"]: item for item in items}
        self.assertIsNone(by_name["资料"]["size"])
        self.assertEqual(by_name["说明.txt"]["size"], len("案件说明".encode("utf-8")))
        self.assertTrue(by_name["说明.txt"]["ai_supported"])
        self.assertEqual(by_name["说明.txt"]["finder_tags"], [])

    def test_finder_tags_decode_binary_plist_color_suffixes(self):
        payload = plistlib.dumps(["Red\n6", "Blue\n3", "自定义标签"], fmt=plistlib.FMT_BINARY)
        self.assertEqual(_parse_finder_tags(payload), [
            {"name": "Red", "color": "red", "color_index": 6},
            {"name": "Blue", "color": "blue", "color_index": 3},
            {"name": "自定义标签", "color": None, "color_index": None},
        ])

    def test_finder_tags_are_read_without_following_symlinks(self):
        path = self.root / "标记文件.txt"
        path.write_text("标签", encoding="utf-8")
        payload = plistlib.dumps(["Green\n4"], fmt=plistlib.FMT_BINARY)
        completed = subprocess.CompletedProcess([], 0, payload.hex().encode("ascii"), b"")
        with patch("backend.case_files.shutil.which", return_value="/usr/bin/xattr"), \
             patch("backend.case_files.subprocess.run", return_value=completed) as run:
            self.assertEqual(_finder_tags_for_path(path)[0]["color"], "green")
        run.assert_called_once_with(
            ["xattr", "-px", "com.apple.metadata:_kMDItemUserTags", str(path)],
            capture_output=True,
            timeout=1,
        )

    def test_finder_color_update_preserves_existing_tag_names(self):
        path = self.root / "标记文件.txt"
        path.write_text("标签", encoding="utf-8")
        with patch("backend.case_files._finder_tags_for_path", return_value=[
            {"name": "重要", "color": "red", "color_index": 6},
            {"name": "待核对", "color": None, "color_index": None},
        ]):
            self.assertEqual(
                _finder_tag_values_for_color(path, 3),
                ["重要\n3", "待核对"],
            )

    def test_finder_color_update_creates_a_color_tag_when_unmarked(self):
        path = self.root / "未标记文件.txt"
        path.write_text("标签", encoding="utf-8")
        with patch("backend.case_files._finder_tags_for_path", return_value=[]):
            self.assertEqual(_finder_tag_values_for_color(path, 6), ["红色\n6"])

    def test_finder_color_clear_keeps_tag_names_without_colors(self):
        path = self.root / "标记文件.txt"
        path.write_text("标签", encoding="utf-8")
        with patch("backend.case_files._finder_tags_for_path", return_value=[
            {"name": "重要", "color": "red", "color_index": 6},
            {"name": "待核对", "color": None, "color_index": None},
        ]):
            self.assertEqual(_finder_tag_values_for_color(path, None), ["重要", "待核对"])

    def test_finder_color_clear_updates_legacy_finder_info_bits(self):
        path = self.root / "标记文件.txt"
        path.write_text("标签", encoding="utf-8")
        with patch("backend.case_files._finder_tag_values_for_color", return_value=["重要"]), \
             patch("backend.case_files._write_finder_tag_values"), \
             patch("backend.case_files._set_finder_info_color") as set_color:
            _apply_finder_tag_values([path], None)
        set_color.assert_called_once_with(path, None)

    def test_finder_info_color_bits_are_changed_without_overwriting_other_flags(self):
        path = self.root / "标记文件.txt"
        path.write_text("标签", encoding="utf-8")
        payload = bytearray(32)
        payload[8] = 0xA5
        payload[9] = 0xFF
        with patch("backend.case_files._read_finder_info", return_value=bytes(payload)), \
             patch("backend.case_files._write_finder_info") as write_info:
            _set_finder_info_color(path, None)
        updated = write_info.call_args.args[1]
        self.assertEqual(updated[8], 0xA5)
        self.assertEqual(updated[9], 0xF1)

    def test_finder_info_color_setting_preserves_other_flags(self):
        path = self.root / "标记文件.txt"
        path.write_text("标签", encoding="utf-8")
        payload = bytearray(32)
        payload[9] = 0xF1
        with patch("backend.case_files._read_finder_info", return_value=bytes(payload)), \
             patch("backend.case_files._write_finder_info") as write_info:
            _set_finder_info_color(path, 3)
        updated = write_info.call_args.args[1]
        self.assertEqual(updated[9], 0xF7)

    def test_empty_finder_tag_values_remove_the_xattr(self):
        path = self.root / "标记文件.txt"
        path.write_text("标签", encoding="utf-8")
        with patch("backend.case_files.os.removexattr", create=True) as remove_xattr:
            _write_finder_tag_values(path, [])
        remove_xattr.assert_called_once_with(
            path, "com.apple.metadata:_kMDItemUserTags", follow_symlinks=False
        )

    def test_missing_finder_tag_xattr_is_already_clear(self):
        path = self.root / "标记文件.txt"
        path.write_text("标签", encoding="utf-8")
        missing = OSError(errno.ENODATA, "missing")
        with patch("backend.case_files.os.removexattr", create=True, side_effect=missing):
            _write_finder_tag_values(path, [])

    def test_finder_color_targets_include_folder_descendants_without_links(self):
        folder = self.root / "案件文件夹"
        nested = folder / "子文件夹"
        nested.mkdir(parents=True)
        child = nested / "证据.txt"
        child.write_text("证据", encoding="utf-8")
        outside = self.root.parent / f"{self.root.name}-outside"
        outside.mkdir(exist_ok=True)
        try:
            (folder / "外部链接").symlink_to(outside, target_is_directory=True)
            targets = _finder_tag_targets([folder])
            self.assertIn(folder, targets)
            self.assertIn(nested, targets)
            self.assertIn(child, targets)
            self.assertNotIn(folder / "外部链接", targets)
            self.assertNotIn(outside, targets)
        finally:
            (folder / "外部链接").unlink(missing_ok=True)
            outside.rmdir()

    def test_hidden_items_are_optional(self):
        (self.root / ".secret.txt").write_text("secret", encoding="utf-8")
        hidden = _directory_items(self.root, self.root, show_hidden=False)
        shown = _directory_items(self.root, self.root, show_hidden=True)
        self.assertNotIn(".secret.txt", {item["name"] for item in hidden})
        self.assertIn(".secret.txt", {item["name"] for item in shown})

    def test_index_cache_invalidates_when_file_changes(self):
        path = self.root / "证据.txt"
        path.write_text("第一版证据内容。" * 80, encoding="utf-8")
        stored = _store_index(self.get_db, 1, "证据.txt", path, path.read_text(encoding="utf-8"))
        self.assertTrue(stored["id"])
        self.assertIsNotNone(_cached_index(self.get_db, 1, "证据.txt", path))
        path.write_text("第二版证据内容，已经发生变化。" * 80, encoding="utf-8")
        self.assertIsNone(_cached_index(self.get_db, 1, "证据.txt", path))

    def test_only_word_cache_refreshes_for_symbol_extraction(self):
        from backend import case_files, case_folder_materials
        from docx import Document

        word, plain = self.root / '费用.DOCX', self.root / '说明.txt'
        doc = Document()
        doc.add_paragraph('是否主张费用 是☑')
        doc.save(word)
        plain.write_text('费用说明', encoding='utf-8')
        for path in (word, plain):
            _store_index(self.get_db, 1, path.name, path, '费用说明')

        def cached_names():
            with patch.object(case_files, '_bound_root', return_value=self.root), \
                    patch.object(case_folder_materials, 'get_case_folder_names', return_value={'ai_answer':'成果'}):
                materials = case_folder_materials.Materials(
                    self.get_db, 1, '费用', '', 'smart', None, None, None, None, ['__CASE_ROOT__'])
                return {materials.entries[i].relative for i in materials.cache_hits(['费用'])}

        self.assertEqual(cached_names(), {word.name, plain.name})
        with self.get_db() as conn:
            conn.execute('UPDATE case_manager_local_file_index SET parser_version=?', (PARSER_VERSION,))
        self.assertIsNone(_cached_index(self.get_db, 1, word.name, word))
        self.assertIsNotNone(_cached_index(self.get_db, 1, plain.name, plain))
        self.assertEqual(cached_names(), {plain.name})

    def test_index_path_is_rewritten_after_local_rename(self):
        path = self.root / "原名称.txt"
        path.write_text("可供检索的案件事实。" * 80, encoding="utf-8")
        _store_index(self.get_db, 1, "原名称.txt", path, path.read_text(encoding="utf-8"))
        renamed = self.root / "新名称.txt"
        path.rename(renamed)
        _rewrite_index_paths(self.get_db, 1, "原名称.txt", "新名称.txt")
        self.assertIsNotNone(_cached_index(self.get_db, 1, "新名称.txt", renamed))
        with self.get_db() as connection:
            old = connection.execute(
                "SELECT 1 FROM case_manager_local_file_index WHERE relative_path='原名称.txt'"
            ).fetchone()
        self.assertIsNone(old)

    def test_chunks_overlap_and_relevant_chunks_rank_first(self):
        pieces = _chunks("甲" * 5000, limit=1000, overlap=100)
        self.assertGreater(len(pieces), 5)
        rows = [
            {"chunk_text": "一般背景", "display_name": "a", "chunk_index": 0},
            {"chunk_text": "建设工程价款优先受偿权与工程款", "display_name": "b", "chunk_index": 0},
        ]
        ranked = _score_chunks("建设工程价款优先受偿权", rows)
        self.assertEqual(ranked[0]["display_name"], "b")

    def test_page_and_worksheet_markers_become_citation_locators(self):
        located = _located_chunks("【第 2 页】\n本页证据内容\n\n【工作表：合同清单】\n表格数据")
        self.assertEqual(located[0][1], "第 2 页")
        self.assertEqual(located[-1][1], "工作表：合同清单")

    def test_unpaginated_chunks_do_not_claim_original_paragraph_numbers(self):
        located=_located_chunks('甲签约。\n乙付款。')
        self.assertEqual(len(located),1)
        self.assertIn('提取文本片段',located[0][1])
        self.assertIn('未取得原件页码或段落位置',located[0][1])

    def test_copy_destination_uses_finder_like_duplicate_names(self):
        source = self.root / "证据.pdf"
        source.write_text("one", encoding="utf-8")
        first = _copy_destination(source, self.root)
        self.assertEqual(first.name, "证据 副本.pdf")
        first.write_text("two", encoding="utf-8")
        self.assertEqual(_copy_destination(source, self.root).name, "证据 副本 2.pdf")

    def test_copy_destination_never_replaces_item_in_another_folder(self):
        source_dir = self.root / "来源"
        target_dir = self.root / "目标"
        source_dir.mkdir()
        target_dir.mkdir()
        source = source_dir / "证据.txt"
        source.write_text("source", encoding="utf-8")
        (target_dir / source.name).write_text("existing", encoding="utf-8")
        with self.assertRaises(HTTPException) as raised:
            _copy_destination(source, target_dir)
        self.assertEqual(raised.exception.status_code, 409)

    def test_ai_folder_selection_expands_supported_files_recursively(self):
        folder = self.root / "证据目录"
        nested = folder / "第二层"
        nested.mkdir(parents=True)
        (folder / "起诉状.pdf").write_bytes(b"%PDF-test")
        (nested / "清单.xlsx").write_bytes(b"sheet")
        (nested / "视频.mp4").write_bytes(b"video")
        (nested / ".隐藏.txt").write_text("hidden", encoding="utf-8")
        expanded = _expand_ai_paths(self.root, ["证据目录"])
        self.assertEqual(expanded, ["证据目录/起诉状.pdf", "证据目录/第二层/清单.xlsx"])

    def test_ai_folder_selection_deduplicates_explicit_child_file(self):
        folder = self.root / "材料"
        folder.mkdir()
        (folder / "说明.txt").write_text("text", encoding="utf-8")
        expanded = _expand_ai_paths(self.root, ["材料", "材料/说明.txt"])
        self.assertEqual(expanded, ["材料/说明.txt"])


class FileEvidenceAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_worker_retains_request_budget_and_leaves_loop_available(self):
        import asyncio
        import threading
        from backend import ai_context, case_files
        main_thread = threading.get_ident()
        rows = [{'relative_path':'a','display_name':'a.txt','chunk_index':0,'locator':'原文',
                 'chunk_text':'original material. '*3000}]
        state = {'budget':24000}
        token = ai_context.CURRENT.set(state)
        original = case_files._budgeted_file_chunks
        def select(*args):
            self.assertNotEqual(threading.get_ident(), main_thread)
            self.assertIs(ai_context.CURRENT.get(), state)
            return original(*args)
        try:
            with patch.object(case_files, '_budgeted_file_chunks', side_effect=select):
                selected, partial = await asyncio.wait_for(case_files._select_file_evidence(
                    '总结材料', rows, 'deepseek-flash', ''), timeout=5)
            self.assertTrue(partial)
            self.assertLess(sum(len(r['chunk_text']) for r in selected),len(rows[0]['chunk_text']))
        finally:
            ai_context.CURRENT.reset(token)

    async def test_cancellation_signals_the_selection_worker(self):
        import asyncio
        import threading
        from backend import case_files
        started, stopped = threading.Event(), threading.Event()
        def select(question, rows, model, skill, cancelled):
            started.set()
            while not cancelled():
                if stopped.wait(.005):
                    return [], True
            stopped.set()
            raise asyncio.CancelledError()
        with patch.object(case_files, '_budgeted_file_chunks', side_effect=select):
            task = asyncio.create_task(case_files._select_file_evidence('总结材料', [], 'fixture', ''))
            try:
                self.assertTrue(await asyncio.get_running_loop().run_in_executor(None, started.wait, 2))
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                self.assertTrue(await asyncio.get_running_loop().run_in_executor(None, stopped.wait, 2))
            finally:
                stopped.set()
                if not task.done():
                    task.cancel()

    async def test_sync_parser_runs_off_loop_and_async_parser_remains_supported(self):
        import threading
        from backend.case_files import _parse_ai_file
        from backend import ai_context
        main_thread = threading.get_ident()
        state = {'budget':12000}
        def sync_parser(path, consent):
            self.assertNotEqual(threading.get_ident(), main_thread)
            self.assertIs(ai_context.CURRENT.get(), state)
            return {'content':'原文'}
        async def async_parser(path, consent):
            self.assertEqual(threading.get_ident(), main_thread)
            return {'content':'原文'}
        token = ai_context.CURRENT.set(state)
        try:
            self.assertEqual(await _parse_ai_file(sync_parser, Path('fixture'), False), {'content':'原文'})
            self.assertEqual(await _parse_ai_file(async_parser, Path('fixture'), False), {'content':'原文'})
        finally:
            ai_context.CURRENT.reset(token)


if __name__ == "__main__":
    unittest.main()
