"""Evidence type checks only remove unwarranted certainty."""
import unittest

from backend.evidence_semantics import court_reason_gap, evidence_gap, quote_context


class EvidenceSemanticsTests(unittest.TestCase):
    def test_roles_are_local_descriptions_not_a_decision_on_truth(self):
        from backend.evidence_semantics import evidence_roles
        for text, expected in (
            ('原告诉称，甲已付款。', ['当事人陈述']),
            ('原告请求法院判令被告支付货款。', ['当事人陈述']),
            ('被告辩称一审法院认定甲已付款。', ['当事人陈述']),
            ('被告辩称“法院认定甲已付款”。', ['当事人陈述']),
            ('双方已约定甲应于下月实际支付货款。', ['合同约定']),
            ('本院查明，甲方已支付货款。', ['法院认定', '实际履行']),
            ('本院认为，此份收据不足以证明甲已付款。', ['法院认定']),
            ('法院判令甲于十日内支付货款。', ['法院认定']),
            ('银行流水显示甲已转账10万元。', ['实际履行']),
            ('甲方已交货。', ['实际履行']),
            ('甲方未实际付款。', []),
            ('是否已支付货款？', []),
            ('证明目的：甲已付款。', []),
            ('甲方付款期限已经届满。', []),
            ('甲方已就付款问题提出质疑。', []),
            ('甲方已签署支付协议。', []),
            ('付款凭证显示甲未实际付款。', []),
            ('实际付款日期栏为空。', []),
            ('如甲方已履行付款义务，乙方应交货。', []),
            ('银行流水.pdf', []),
            ('合同约定甲应支付货款，流水显示甲已支付货款。', ['合同约定', '实际履行']),
            ('原告诉称甲已付款。本院查明甲尚未支付。', ['当事人陈述', '法院认定']),
        ):
            with self.subTest(text=text):
                self.assertEqual(evidence_roles(text), expected)

    def test_transaction_is_not_itself_a_ruling_or_an_agreement(self):
        transfer = '银行流水显示甲已支付货款10万元。'
        term = '合同约定甲应当支付货款10万元。'
        for claim, proof in (('法院认定甲已支付货款10万元', '法院认定甲已支付货款10万元。'),
                             ('合同约定甲应当支付货款10万元', term)):
            with self.subTest(claim=claim):
                self.assertTrue(evidence_gap(claim, [transfer]))
                self.assertFalse(evidence_gap(claim, [transfer, proof]))
        self.assertFalse(evidence_gap('甲已支付货款10万元', [transfer]))
        self.assertFalse(evidence_gap('银行流水显示甲已支付货款10万元', [transfer]))
        self.assertTrue(evidence_gap('法院认定甲已付款', ['原告诉称法院认定甲已付款。']))
        for quote in ('本院认为，无法认定甲已付款。', '该凭证未能证实甲已付款。', '付款凭证显示甲未实际付款。'):
            with self.subTest(quote=quote):
                self.assertTrue(evidence_gap('甲已付款', [quote]))

    def test_multiple_explicit_details_must_belong_to_one_event(self):
        claim = '甲合同第二期货款10万元已支付'
        for source in (
            '甲合同约定第二期应支付货款10万元，银行流水显示，甲合同第一期货款10万元已支付。',
            '被告辩称，甲合同第二期货款10万元已支付，但本院查明，乙合同第二期货款10万元已支付。',
            '甲合同第一期货款10万元已支付，乙合同第二期货款10万元已支付。',
            '甲合同第二期货款仅已支付1万元，乙合同第二期货款10万元已支付。',
        ):
            with self.subTest(source=source):
                self.assertTrue(evidence_gap(claim, [source]))
                self.assertFalse(evidence_gap(claim, [source, '银行流水显示，甲合同第2期货款10万元已支付。']))
        claim = '甲方已向乙方支付10万元'
        term = '合同约定甲方应向乙方支付10万元。'
        for proof in ('甲方已向丙方支付10万元', '丙方已收到10万元'):
            with self.subTest(proof=proof):
                self.assertTrue(evidence_gap(claim, [term, proof]))
        for proof in ('甲方已向乙方支付10万元', '乙方已收到10万元', '原告已收到10万元', '丙方代乙方收款10万元'):
            with self.subTest(proof=proof):
                self.assertFalse(evidence_gap(claim, [term, proof]))

    def test_explicit_contract_and_installment_scope(self):
        from backend.evidence_semantics import event_scope, event_scope_conflict, event_scope_values
        first = event_scope('甲合同（合同编号：HT-01）的第二期货款')
        self.assertEqual(first, {'contract_label':'甲', 'contract_id':'HT-01', 'installment':'2'})
        self.assertEqual(first, event_scope('甲合同，合同号为ｈｔ－０１， 第 ２ 期'))
        self.assertEqual(event_scope_conflict(first, event_scope('乙合同第二期')), 'contract_label')
        self.assertEqual(event_scope_conflict(first, event_scope('合同编号 HT-02 第二期')), 'contract_id')
        self.assertEqual(event_scope_conflict(first, event_scope('甲合同第十二期')), 'installment')
        self.assertEqual(event_scope_conflict(first, event_scope('甲合同的另一笔款项')), '')
        self.assertEqual(event_scope('本合同甲方签字，乙方分期付款。'), {})
        self.assertEqual(event_scope('按照该合同甲已付款。'), {})
        self.assertEqual(event_scope('甲合同第二期、乙合同第二期'), {'installment':'2'})
        self.assertEqual(event_scope_values('合同A第1期，B合同第二期和第2期'), {
            'contract_label':{'A','B'}, 'installment':{'1','2'}})
        self.assertNotIn('installment', event_scope('第一至第三期'))
        self.assertEqual(event_scope('合同编号HT-A、HT-B'), {})
        self.assertEqual(event_scope_values('合同编号HT-A、HT-B'), {'contract_id':{'HT-A','HT-B'}})

    def test_same_amount_does_not_identify_a_contract_or_installment(self):
        claim = '甲合同第二期货款10万元已支付'
        for proof, field in (
            ('乙合同第二期货款10万元已支付。', '合同'),
            ('甲合同第一期货款10万元已支付。', '期次'),
        ):
            for premises in ([], ['甲合同约定第二期应支付货款10万元。']):
                with self.subTest(proof=proof, premises=premises):
                    self.assertIn(field, evidence_gap(claim, [*premises, proof]))
                    self.assertFalse(evidence_gap(claim, [*premises, proof, '甲合同第2期已支付100000元。']))
        self.assertIn('合同编号', evidence_gap('合同编号HT-01项下已支付10万元',
                                         ['银行流水显示合同编号HT-02项下已支付10万元']))
        self.assertIn('合同', evidence_gap('甲合同约定应当支付10万元', ['乙合同约定应当支付10万元']))
        self.assertIn('合同', evidence_gap('甲合同项下货物已交付', ['乙合同项下货物已交付']))
        for proof in ('甲合同第2期已支付10万元', '乙方已支付10万元', '甲合同第二期、第三期已支付',
                      '甲合同、乙合同第二期均已支付'):
            with self.subTest(proof=proof):
                self.assertFalse(evidence_gap(claim, [proof]))

    def test_reported_and_original_findings_have_different_scope(self):
        for claim, excerpt in (
            ('法院查明甲已支付货款', '被告辩称甲已支付货款'),
            ('仲裁庭认定款项已付清', '申请人陈述款项已付清'),
            ('本院认为合同有效', '一审法院认为合同有效'),
            ('二审法院认定已交货', '原审判决认定已交货'),
            ('法院判令甲支付货款', '原告请求判令甲支付货款'),
            ('甲已付款', '证明目的：甲已付款'),
            ('原告已交货', '原告主张已交货，但本院查明未交货。'),
            ('原告已付款', '原告主张已付款，本院认为该收据不能证明其已经付款。'),
        ):
            with self.subTest(claim=claim):
                self.assertTrue(evidence_gap(claim, [excerpt]))
        for claim, excerpt in (
            ('甲方自称甲已支付货款', '甲方自称甲已支付货款'),
            ('一审法院认为合同有效', '一审法院认为合同有效'),
            ('甲已支付货款', '原告主张未付款。转账凭证显示甲已支付货款。'),
            ('法院查明甲已付款', '原告主张甲已付款，本院查明确实如此'),
            ('并不能据此认定甲已支付货款', '被告辩称甲已支付货款'),
            ('甲已付清款项', '甲已付清款项。另被告主张未收到其他货物。'),
            ('甲已付款', '被告辩称甲已付款，本院对此予以采信。'),
            ('甲已支付货款', '本院查明，甲于2024年1月1日按合同约定支付货款100元。'),
            ('甲实际支付100元', '约定付款期限届满，甲实际支付100元。'),
            ('原告请求法院判令甲支付货款', '原告诉称，甲欠付货款'),
            ('证据拟证明甲已付款', '证明目的：甲已付款'),
        ):
            with self.subTest(claim=claim):
                self.assertEqual(evidence_gap(claim, [excerpt]), '')

    def test_courts_ruling_on_a_request_is_not_the_request_itself(self):
        request = '原告请求判令被告支付货款'
        self.assertTrue(court_reason_gap(request, request))
        for decision in ('本院认为，' + request + '，符合法律规定，予以支持。',
                         '原告主张返还价款，本院不予支持。'):
            self.assertFalse(court_reason_gap(decision, decision))

    def test_obligation_negation_and_occurrence_are_distinct(self):
        for excerpt in ('甲应支付货款', '双方已经约定甲应支付货款', '甲尚未支付货款',
                        '双方约定甲须于三日内实际支付货款', '甲承诺下月支付货款'):
            with self.subTest(excerpt=excerpt):
                self.assertTrue(evidence_gap('甲已支付货款', [excerpt]))
        for text in ('甲尚未支付货款', '双方已约定甲应支付货款', '甲已支付合同约定的货款',
                     '双方约定甲应付款，甲已支付货款', '应当核对甲是否已付款', '双方同意将于下月支付货款'):
            with self.subTest(text=text):
                self.assertFalse(evidence_gap(text, [text]))
        self.assertFalse(evidence_gap('甲已支付货款', ['约定甲应支付货款', '甲已汇款']))
        self.assertFalse(evidence_gap('甲已支付货款', ['合同约定乙应交货。银行流水显示甲已转账。']))

    def test_actual_delivery_cannot_be_inferred_from_signature_or_deeming(self):
        self.assertTrue(evidence_gap('乙已实际签收通知书', ['按地址寄出即视为送达']))
        self.assertTrue(evidence_gap('判决书于3日送达', ['判决书落款为3日']))
        self.assertTrue(evidence_gap('通知书已于3日送达', ['送达通知书落款为3日']))
        self.assertFalse(evidence_gap('视为送达', ['按地址寄出即视为送达']))
        self.assertFalse(evidence_gap('乙已签收', ['通知书落款为3日。送达回证载明乙于6日签收。']))
        self.assertFalse(evidence_gap('尚无法确认送达时间', ['通知书落款为3日']))

    def test_independent_evidence_must_concern_the_same_payment(self):
        claim = '甲方已支付货款100万元'
        contract = '合同约定甲方应支付货款100万元'
        for passages in (
            [contract, '流水显示甲方已支付货款10万元'],
            [contract + '，甲方实际支付货款10万元。'],
            ['原告主张甲方已支付100万元，但本院查明甲方已支付10万元。'],
            [contract, '乙方已支付货款100万元'],
            [contract, '乙方已向甲方支付100万元'],
            [contract, '甲方已收款100万元'],
            ['甲方尚未支付100万元。收款账户为乙方。'],
        ):
            with self.subTest(passages=passages):
                self.assertTrue(evidence_gap(claim, passages))
        for passages in (
            [contract, '甲方已支付货款1,000,000.00元。'],
            [contract, '甲方已支付１，０００，０００元。'],
            [contract + '，甲方实际支付货款100万元。'],
            [contract, '乙方已收款100万元。'],
            [contract, '乙方已收到甲方汇入的100万元。'],
            [contract, '乙方已收到100万元。'],
            [contract, '乙方代为支付100万元。'],
            [contract, '原告已支付100万元。'],
            [contract, '甲方已支付10万元。甲方另支付90万元。'],
            [contract, '甲方已支付10万元。银行流水显示甲方已汇款100万元。'],
        ):
            with self.subTest(passages=passages):
                self.assertFalse(evidence_gap(claim, passages))
        self.assertFalse(evidence_gap('甲方已合计支付100万元', [contract, '甲方已支付10万元。']))
        self.assertTrue(evidence_gap('甲方已收到货款100万元', ['合同约定乙方应向甲方支付货款100万元。']))
        self.assertTrue(evidence_gap(claim, ['约定支付10万元。']))

    def test_service_date_must_match_the_receipt_not_the_document_date(self):
        document = '裁定书落款为2024年1月1日'
        receipt = '回证载明乙于2024年1月11日签收'
        for separator in ('。', '，'):
            with self.subTest(separator=separator):
                quote = document + separator + receipt
                self.assertTrue(evidence_gap('乙于2024年1月1日签收', [quote]))
                self.assertFalse(evidence_gap('乙于2024-01-11签收', [quote]))
                self.assertFalse(evidence_gap('乙已签收', [quote]))

    def test_unproved_payment_is_not_an_affirmative_finding(self):
        claim = '法院认定甲已支付货款'
        denial = '本院认为，该凭证不足以证明甲已支付货款'
        self.assertTrue(evidence_gap(claim, [quote_context('甲已支付货款', denial)]))
        refusal = '本院对甲已支付货款的主张不予采信。'
        self.assertTrue(evidence_gap(claim, [refusal]))
        self.assertFalse(evidence_gap(refusal, [refusal]))
        for text in ('本院查明甲已支付货款，但不足以证明乙已交货。',
                     '该凭证并非不能证明甲已支付货款。',
                     '该凭证不能证明甲已支付货款的性质。',
                     '甲已支付货款，对乙主张的利息不予采信。',
                     '书面收据不足以证明甲已支付货款，但本院另查明甲已支付货款。'):
            with self.subTest(text=text):
                self.assertFalse(evidence_gap(claim, [text]))

    def test_excerpt_uses_its_own_sentence_and_retains_other_occurrences(self):
        phrase = '甲已支付全部货款'
        claim = '法院认定' + phrase
        first = '原告诉称，' + phrase
        finding = '本院查明，' + phrase
        self.assertTrue(evidence_gap(claim, [quote_context(phrase, '法院查明，另有一笔款项。' + first)]))
        self.assertFalse(evidence_gap(claim, [quote_context(phrase, first + '。' + finding)]))
        self.assertTrue(evidence_gap(claim, [quote_context(phrase, first.replace('支付', '支\n付'))]))
