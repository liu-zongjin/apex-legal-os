import json
import unittest
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from backend.material_analysis import InvalidAnalysis, build_artifacts, literal_quote, source_passages, validate_items


def source(text, identifier='1'):
    return {'id': identifier, 'text': text, 'path': 'anonymous.pdf', 'sha256': 'fixture-hash',
            'locator': '第1页', 'chunk_index': 0}


def proposal(reference):
    return {'items': [{'title': '付款陈述待核', 'type': 'issue', 'analysis': '陈述是否有凭证支持仍待核对。',
                       'evidence': [reference], 'follow_up': '核对凭证。'}]}


class MaterialAnalysisCitationTests(unittest.TestCase):
    def test_statement_gap_keeps_literal_source_and_releases_no_false_claim(self):
        claim = '甲方已支付货款100元'
        for row, ref in (
            (source('合同约定甲方应支付货款100元。'), {'source_id':'1', 'passage_id':'1:1'}),
            (source('原告诉称，甲方已支付货款100元。'), {'source_id':'1', 'quote':claim}),
        ):
            for body in (claim, '详见引文。'):
                with self.subTest(ref=ref, body=body):
                    data = proposal(ref)
                    data['items'][0].update(type='statement', title=claim, analysis=body, follow_up=claim)
                    item = validate_items(data, [row])[0]
                    self.assertEqual((item['type'], item['review_status']), ('gap', 'pending'))
                    self.assertNotIn(claim, item['title'] + item['analysis'] + item['follow_up'])
                    evidence = item['evidence'][0]
                    self.assertEqual(evidence['sha256'], row['sha256'])
                    self.assertEqual(evidence['quote'], row['text'][evidence['quote_start']:evidence['quote_end']])

    def test_attributed_or_independently_supported_statement_stays_intact(self):
        rows = [source('合同约定甲方应支付货款100元。'), source('银行流水显示甲方已支付货款100元。', '2')]
        claim = '甲方已支付货款100元'
        for kind, text, count in (
            ('statement', '原告诉称' + claim, 1),
            ('statement', claim + '是否属实仍待核。', 1),
            ('issue', claim, 1),
            ('statement', claim, 2),
        ):
            with self.subTest(text=text, kind=kind):
                data = proposal({'source_id':'1', 'passage_id':'1:1'})
                data['items'][0].update(type=kind, title='货款', analysis=text)
                if count == 2:
                    data['items'][0]['evidence'].append({'source_id':'2', 'passage_id':'2:1'})
                item = validate_items(data, rows)[0]
                self.assertEqual((item['type'], item['analysis'], len(item['evidence'])), (kind, text, count))

    def test_passage_selection_uses_unchanged_original_pdf_text(self):
        row = source('甲方主张：截至\n2026 年 1 月 1 日，\n乙方尚未支付 10000 元。')
        passage = source_passages(row)[0]
        result = validate_items(proposal({'source_id': '1', 'passage_id': passage['id']}), [row])
        ref = result[0]['evidence'][0]
        self.assertEqual(ref['quote'], row['text'])
        self.assertEqual(row['text'][ref['quote_start']:ref['quote_end']], ref['quote'])
        self.assertEqual(ref['match'], 'passage')
        self.assertEqual(result[0]['review_status'], 'pending')

    def test_legacy_quote_aligns_only_layout_and_exports_original(self):
        row = source('前文。乙方尚未\n支付\u00a010000 元。后文。')
        ref = validate_items(proposal({'source_id': '1', 'quote': '乙方尚未支付10000元。'}), [row])[0]['evidence'][0]
        self.assertEqual(ref['quote'], '乙方尚未\n支付\u00a010000 元。')
        self.assertEqual(ref['match'], 'layout_aligned')
        self.assertEqual(row['text'][ref['quote_start']:ref['quote_end']], ref['quote'])

    def test_negation_numbers_and_punctuation_must_not_be_rewritten(self):
        text = '乙方尚未支付10000元。'
        for quote in ('乙方已经支付10000元。', '乙方尚未支付100000元。', '乙方尚未支付10000元！'):
            with self.subTest(quote=quote):
                self.assertIsNone(literal_quote(text, quote))
                with self.assertRaises(InvalidAnalysis):
                    validate_items(proposal({'source_id': '1', 'quote': quote}), [source(text)])

    def test_passage_cannot_be_moved_to_another_source(self):
        with self.assertRaises(InvalidAnalysis):
            validate_items(proposal({'source_id': '2', 'passage_id': '1:1'}),
                           [source('甲方主张未收到款项。'), source('乙方否认欠款。', '2')])

    def test_missing_source_and_invented_passages_fail(self):
        for ref in ({'source_id': '99', 'passage_id': '1:1'}, {'source_id': '1', 'passage_id': '1:99'}):
            with self.subTest(ref=ref), self.assertRaises(InvalidAnalysis):
                validate_items(proposal(ref), [source('匿名材料记载付款争议。')])

    def test_excerpts_remain_bounded_and_deterministic_for_long_pages(self):
        row = source(('匿名原文中保留换行和空格。\n' * 240) + '末尾。')
        passages = source_passages(row)
        self.assertEqual(passages, source_passages(row))
        self.assertGreater(len(passages), 1)
        self.assertTrue(all(len(p['text']) <= 320 for p in passages))
        for part in passages:
            self.assertEqual(row['text'][part['start']:part['end']], part['text'])
        self.assertEqual(''.join(p['text'].replace('\n', '') for p in passages), row['text'].replace('\n', ''))

    def test_existing_literal_quote_contract_stays_compatible(self):
        row = source('匿名材料记载付款争议。')
        result = validate_items(proposal({'source_id': '1', 'quote': row['text']}), [row])
        self.assertEqual(result[0]['evidence'][0]['match'], 'literal')

    def test_invalid_item_never_partially_publishes_the_batch(self):
        data = proposal({'source_id': '1', 'passage_id': '1:1'})
        data['items'].extend(proposal({'source_id': '1', 'passage_id': 'invented'})['items'])
        with self.assertRaises(InvalidAnalysis) as raised:
            validate_items(data, [source('匿名材料记载付款争议。')])
        self.assertEqual(raised.exception.diagnostic['item'], 2)
        self.assertEqual(raised.exception.diagnostic['reference'], 1)

    def test_report_cites_repeated_original_once_in_an_appendix(self):
        row = source('乙方尚未支付10000元。')
        item = validate_items(proposal({'source_id': '1', 'passage_id': '1:1'}), [row])[0]
        job = {'analysis_goal': '核对付款情况', 'sources': [row], 'coverage': {'chunks': 1},
               'analysis_items': [item, {**item, 'title': '另一项待核问题'}],
               'timeline_events': [{'date_text': '', 'description': '匿名付款争议', 'evidence': item['evidence']}]}
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            build_artifacts(job, folder)
            report = (folder / '材料分析草稿.md').read_text()
            self.assertEqual(report.count(row['text']), 1)
            self.assertEqual(report.count('依据：[1]'), 2)
            self.assertLess(report.index('待关注的问题'), report.index('时间线（待复核）'))
            self.assertGreater(report.index(row['text']), report.index('## 原文依据'))
            from docx import Document
            paragraphs = '\n'.join(p.text for p in Document(folder / '材料分析草稿.docx').paragraphs)
            self.assertEqual(paragraphs.count(row['text']), 1)


class MaterialAnalysisResumeTests(unittest.IsolatedAsyncioTestCase):
    async def test_resume_rechecks_saved_statement_without_calling_model(self):
        from docx import Document
        from backend.material_analysis import analyze, VERSION
        row = source('合同约定甲方应支付货款100元。')
        saved = validate_items(proposal({'source_id':'1', 'passage_id':'1:1'}), [row])[0]
        claim = '甲方已支付货款100元'
        saved.update(type='statement', title=claim, analysis=claim, follow_up=claim)
        job = dict(analysis_goal='核对付款', sources=[row], coverage={'chunks':1}, analysis_batches=[0],
                   analysis_complete=True, analysis_version=2, analysis_items=[saved])
        async def write(_job, writer, *args):
            writer(*args)
        service = Mock(read_sources=AsyncMock(return_value=[row]), call_ai=AsyncMock(), write_artifacts=write)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            await analyze(service, folder, job, folder)
            service.call_ai.assert_not_awaited()
            self.assertEqual(saved['type'], 'statement')
            self.assertEqual(job['analysis_version'], VERSION)
            self.assertEqual(job['analysis_items'][0]['type'], 'gap')
            audit = (folder / '材料分析来源.json').read_text()
            self.assertEqual(json.loads(audit)['analysis_items'][0]['evidence'], saved['evidence'])
            doc = Document(folder / '材料分析草稿.docx')
            for content in (audit, (folder / '材料分析草稿.md').read_text(), '\n'.join(p.text for p in doc.paragraphs)):
                self.assertIn('材料依据待核', content)
                self.assertIn(row['text'], content)
                self.assertNotIn(claim, content)
