"""Only authorized agent records enter native views. Reply fields never grant file access."""
from io import BytesIO
import json
import unittest

from docx import Document
from fastapi import HTTPException
from openpyxl import load_workbook

from backend.task_case_output import checked_output, copy_text, export, native_record, present, FILES


def receipt_findings():
    receipt = '甲公司已收到工程款10万元。'
    # One identical file and the same proposed findings on every path.
    # The model deliberately declares even false statements supported.
    examples = [
        (receipt, receipt, 'supported'),
        ('甲公司已收到工程款100万元。', receipt, 'inference'),
        ('甲公司已收到工程款100万元。', '甲公司已收到工程款100万元。', 'not_found'),
        ('甲公司未收到工程款10万元。', receipt, 'inference'),
        ('甲公司已支付工程款10万元。', receipt, 'inference'),
        ('乙公司已收到工程款10万元。', receipt, 'inference'),
        ('甲公司已收到工程款10元。', receipt, 'inference'),
    ]
    return receipt, examples


def examples():
    ref = dict(path='材料/合同.pdf', locator='第 2 页', quote='甲公司向乙公司交付商品。', external_path='/private', verified=True)
    event = dict(date_text='2025-01', description='甲公司主张已交付商品。', actors='甲公司', category='交付验收',
                 party='我方', evidence=[ref], review_status='confirmed')
    claim = dict(claim='甲公司已完成交付。', status='supported', reason='该引文记载交付安排。', evidence=[ref],
                 document_locator='第二段', review_status='confirmed')
    return {
        'timeline':dict(timeline_events=[dict(event, date_text='时间待核', evidence=[]), event,
                                         dict(event, date_text='2025-02-03', party='对方', description='乙公司对交付数量提出异议。')]),
        'fact_check':dict(results=[claim, dict(claim, claim='已收到付款。', evidence=[], reason='尚未取得付款凭证。')]),
        'material_analysis':dict(analysis_items=[dict(type='issue',title='交付数量',analysis='应核实实际交付数量。',evidence=[ref]),
                                                  dict(type='statement',title='交付安排',analysis='甲向乙交付。',evidence=[ref])],
                                 timeline_events=[event]),
        'evidence_book':dict(results=[claim],plan_entries=[dict(title='合同',summary='约定交付',purpose='证明交付义务',
                                                               materials=[dict(path=ref['path'],pages='2-3')],claim_ids=[1])]),
        'knowledge_match':dict(knowledge_topics=[dict(question='如何证明货物交付？')], knowledge_recommendations=[
            dict(title='交付争议',types=['support'],topic_ids=[1],reason='说明签收凭证的作用。',limits='需要结合交易习惯。',
                 article_evidence=[dict(path='交付争议', locator='一',quote='签收可作为交付凭证。')],case_evidence=[ref])])
    }


class NativeOutput(unittest.TestCase):
    def test_unverified_findings_keep_original_opinion_and_follow_up(self):
        data = examples()['material_analysis']
        submitted = data['analysis_items'][1]
        submitted['follow_up'] = '建议调取签收回单。'
        output = checked_output('material_analysis', json.dumps(data))
        pending = output['analysis_items'][1]
        self.assertEqual(pending['type'], 'gap')
        self.assertIn('未调阅', pending['verification_note'])
        self.assertEqual(pending['follow_up'], submitted['follow_up'])
        for field in ('title', 'analysis', 'follow_up'):
            self.assertIn(submitted[field], copy_text(output))
        # A record from before citation checks must not regain supported
        # status or lose the original recommendation in the display copy.
        facts = examples()['fact_check']
        previous = checked_output('fact_check', json.dumps(facts))
        record = previous['results'][0]
        record.pop('verification_note')
        record.update(status='supported', reason=facts['results'][0]['reason'])
        task = dict(id='archived', created_at='2026-01-01', workflow='fact_check', case_output=previous)
        shown = native_record(task, 'Kimi')['results'][0]
        self.assertEqual(shown['status'], 'inference')
        self.assertIn('旧版', shown['verification_note'])
        self.assertIn(record['reason'], shown['reason'])
        self.assertEqual(record['status'], 'supported')

    def test_files_use_native_templates_without_trusting_agent_fields(self):
        titles = dict(timeline='案件事实时间轴',fact_check='事实核对报告',material_analysis='材料分析草稿',
                      evidence_book='证据目录',knowledge_match='案件关联知识报告')
        for kind, data in examples().items():
            task = dict(workflow=kind, case_output=checked_output(kind,json.dumps(data)))
            self.assertNotIn('/private',json.dumps(task))
            self.assertNotIn('confirmed',json.dumps(task))
            for name in FILES[kind]:
                with self.subTest(file=name):
                    fmt = name.split('.')[-1]
                    body = export(task,fmt).body
                    if fmt == 'docx':
                        doc = Document(BytesIO(body))
                        self.assertEqual(doc.paragraphs[0].text,titles[kind])
                        self.assertNotIn('已作存在性校验',''.join(p.text for p in doc.paragraphs))
                        if kind == 'evidence_book':
                            self.assertEqual(doc.tables[0].rows[1].cells[-1].text, '2-3')
                    elif fmt == 'xlsx':
                        sheet = load_workbook(BytesIO(body)).active
                        self.assertEqual(sheet.freeze_panes,'A2')
                    elif fmt == 'json':
                        self.assertIn('results' if kind in ('evidence_book','fact_check') else 'sources',json.loads(body))
                    elif fmt == 'md':
                        self.assertTrue(body.startswith(b'# '))
                    elif fmt == 'pdf':
                        self.assertTrue(body.startswith(b'%PDF'))
                    else:
                        self.assertIn(b'<svg',body)
        fact = checked_output('fact_check',json.dumps(examples()['fact_check']))
        self.assertEqual(fact['results'][1]['status'],'inference')
        self.assertFalse(fact['results'][0]['evidence'][0]['verified'])

    def test_free_text_is_never_mapped_to_a_case_record(self):
        task = dict(workflow='timeline',state='done',result='|日期|事件|\n|---|---|\n|2026-01|交付商品|')
        self.assertNotIn('case_output',present(task))
        with self.assertRaises(HTTPException):
            checked_output('timeline',task['result'])

    def test_reject_invalid_shape_before_accepting_output(self):
        for kind in examples():
            for body in ('{}','null','非结构化答复'):
                with self.assertRaises(HTTPException):
                    checked_output(kind,body)
        for kind, data in examples().items():
            if kind == 'knowledge_match':
                data['knowledge_recommendations'][0]['topic_ids'] = [99]
            elif kind == 'evidence_book':
                data['plan_entries'][0]['claim_ids'] = [99]
            else:
                data[next(iter(data))][0]['evidence'] = [None]
            with self.assertRaises(HTTPException):
                checked_output(kind,json.dumps(data))
