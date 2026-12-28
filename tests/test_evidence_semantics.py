"""Evidence type checks only remove unwarranted certainty."""
import unittest

from backend.evidence_semantics import court_reason_gap, evidence_gap, quote_context, support_gap


class EvidenceSemanticsTests(unittest.TestCase):
    def test_spaced_pdf_price_is_checked_without_rewriting_the_quote(self):
        from backend.case_workflows import validate_classification

        quote = '【第 1 页】\n匿名合同\n价款为1 0 0 0 0 元。\n付款日期为2 0 2 6 年1 月1 日。'
        source = dict(id='1', path='合同.pdf', locator='第1页', chunk_index=0, text=quote, sha256='fixture')
        proposed = dict(status='supported', evidence=[dict(source_id='1', quote=quote)])
        for claim in ('价款为10000元。', '价款为1万元。', '付款日期为2026年1月1日。'):
            with self.subTest(claim=claim):
                row = validate_classification(dict(claim=claim), proposed, [source])
                self.assertEqual(row['status'], 'supported')
                self.assertEqual(row['review_status'], 'pending')
                self.assertEqual(row['evidence'][0]['quote'], quote)
        for claim in ('价款为0元。', '价款为10000万元。', '价款为-10000元。', '付款日期为2026年1月2日。'):
            with self.subTest(claim=claim):
                self.assertTrue(support_gap(claim, [(quote, quote)]))

    def test_spaced_price_keeps_sign_unit_and_number_boundaries(self):
        claim = '价款为10000元。'
        for sign in ('-', '−', '负'):
            quote = f'价款为{sign}1 0 0 0 0 元。'
            with self.subTest(sign=sign):
                self.assertTrue(support_gap(claim, [(quote, quote)]))
                self.assertFalse(support_gap('价款为-10000元。', [(quote, quote)]))
        for quote in ('价款为1 0 0 0 0 万元。', '价款为10 000 元。', '价款为1 0  0 0 0 元。',
                      '价款为1 0\n0 0 0 元。', '价款为1 0\t0 0 0 元。', '价款为1 0　0 0 0 元。',
                      '序号 金额\n1 0 0 0 0 元', '价款为1 0 元、0 0 0 元。', '价款为1 0 0 0 0 美元。'):
            with self.subTest(quote=quote):
                self.assertTrue(support_gap(claim, [(quote, quote)]))

    def test_payment_date_cannot_supply_an_issue_date(self):
        claim = '租金收据由出租人于 5 月 5 日出具'
        received = '出租人出具收据，5月5日收到租金38000元。'
        self.assertIn('出具日期', evidence_gap(claim, [received]))
        for text in ('5月5日出具收据，同日收到租金。', '5月5日收到租金，当天出具收据。', '收据出具日期为5月5日。'):
            self.assertFalse(evidence_gap(claim, [text]))
        self.assertFalse(evidence_gap('出租人出具收据，5月5日收到租金', [received]))
        self.assertFalse(evidence_gap('被告说法：尾款已全部支付', ['被告辩称尾款已全部支付。']))

    def test_postposed_attribution_does_not_shield_an_independent_finding(self):
        evidence = ['被告辩称尾款已全部支付。']
        reported = '被告“尾款已全部支付”系答辩意见'
        for claim in (reported + '，非已证实的履行事实', reported + '，非已证实的支付事实',
                      '“尾款已全部支付”仅为被告的答辩意见', '被告辩称“尾款已支付，故可认定已付款”'):
            with self.subTest(claim=claim):
                self.assertFalse(evidence_gap(claim, evidence))
        for claim in (reported + '，法院查明已全部支付', '被告辩称已支付，故可认定已付款',
                      '被告已付款，无法判断是否逾期'):
            with self.subTest(claim=claim):
                self.assertIn('当事人陈述', evidence_gap(claim, evidence))

    def test_incoming_transfer_has_one_amount_and_two_distinct_roles(self):
        receipt = '银行回单，卖方收到买方汇入的12000元。'
        for claim in ('卖方收到买方汇入的1.2万元', '买方已向卖方汇入12000元',
                      '甲方已向乙方支付12000元', '原告已收到12000元', '卖方未收到买方汇入的2万元'):
            with self.subTest(claim=claim):
                self.assertFalse(evidence_gap(claim, [receipt]))
        for field, claim in (('方向', '买方收到卖方汇入的12000元'), ('方向', '卖方已向买方汇入12000元'),
                             ('方向', '卖方于2026年4月1日已向买方支付12000元'),
                             ('金额', '卖方收到买方汇入的21000元')):
            with self.subTest(claim=claim):
                self.assertIn(field, evidence_gap(claim, [receipt]))
                self.assertFalse(evidence_gap(claim, [receipt, claim]))
        self.assertTrue(evidence_gap('乙方收到甲方汇入的5万元', ['乙方未收到甲方汇入的5万元']))
        self.assertFalse(evidence_gap('乙方收到甲方汇入的5万元', ['乙方收到甲方委托丙方汇入的5万元']))

    def test_unilateral_heading_qualifies_its_own_statements(self):
        from backend.evidence_semantics import evidence_roles

        self.assertFalse(evidence_gap('材料未附能够证明实际履行的凭证', ['被告辩称已经履行。']))

        for heading, claim in (('承运人答辩意见。', '甲方已交货'), ('医院对账异议。', '费用已全部付清')):
            with self.subTest(heading=heading):
                statement = heading + claim + '。'
                self.assertEqual(evidence_roles(statement), ['当事人陈述'])
                self.assertEqual(evidence_roles(quote_context(claim, statement)), ['当事人陈述'])
                self.assertIn('当事人陈述', evidence_gap(claim, [statement]))
                self.assertFalse(evidence_gap('被告辩称' + claim, [statement]))
                verified = statement + '本院查明' + claim + '。'
                self.assertEqual(evidence_roles(verified), ['当事人陈述', '法院认定', '实际履行'])
                self.assertFalse(evidence_gap(claim, [verified]))
        self.assertEqual(evidence_roles('法院不予采纳承运人答辩意见。甲方已交货。'), ['实际履行'])

    def test_named_reports_do_not_certify_independent_payment(self):
        from backend.case_files import _audit_folder_answer

        rows = [dict(chunk_text='货运站对账异议。运费已全部付清。')]
        for label in ('**货运站陈述**：', '货运站对账异议称：', '《货运站对账异议》称', '《答辩状》中称'):
            with self.subTest(label=label):
                report = label + '运费已全部付清'
                line = report + '。[FILE:1]'
                self.assertEqual(_audit_folder_answer(line, rows), (line, []))
                for claim in ('运费已付清，' + report, report + '，但本院查明运费已付清',
                              report + '，银行回单显示已付清', report + '，故可认定已付清'):
                    self.assertIn('待核实', _audit_folder_answer(claim + '。[FILE:1]', rows)[0])
        self.assertFalse(evidence_gap('货运站陈述：“运费已付清，银行回单显示已付清”', [rows[0]['chunk_text']]))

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

    def test_party_labels_preserve_reports_but_not_findings(self):
        from backend.evidence_semantics import evidence_roles
        from backend.case_files import _audit_folder_answer

        quote = '被告辩称，已于6月25日通过网银付清第二期进度款48万元，提交了受理单。'
        rows = [{'chunk_text': quote}]
        for label in ('**被告（某公司）**：称', '**被告（某公司）**：主张',
                      '被告 (某公司): 表示', '被告：称', '被告（某公司）称'):
            with self.subTest(label=label):
                answer = f'- {label}已于**6月25日通过网银付清**第二期进度款**48万元**，并提交受理单。[FILE:1]'
                self.assertEqual(_audit_folder_answer(answer, rows), (answer, []))
        for role in ('原告', '第三人', '被上诉人', '申请人', '被申请人', '甲方'):
            with self.subTest(role=role):
                source = f'{role}（某公司）：主张已付清款项。'
                self.assertEqual(evidence_roles(source), ['当事人陈述'])
                self.assertTrue(evidence_gap('款项已付清', [source]))
        self.assertIn('法院认定', evidence_roles('法院认定，被告（某公司）主张的48万元已付清。'))
        self.assertTrue(evidence_gap('法院认定已付清48万元', ['被告主张的事实是已付清48万元。']))
        for claim in ('被告（某公司）已付清48万元', '被告（某公司）：已付清48万元',
                      '被告（某公司）主张的48万元已付清', '法院认定被告已付清48万元',
                      '法院认定已付清48万元，被告（某公司）亦称已付清',
                      '被告（某公司）：主张已付清48万元，法院认定已付清48万元'):
            with self.subTest(claim=claim):
                result, warnings = _audit_folder_answer(claim + '。[FILE:1]', rows)
                self.assertIn('待核实', result)
                self.assertIn('[FILE:1]', result)
                self.assertTrue(warnings)

    def test_limits_of_proof_do_not_hide_an_independent_finding(self):
        source = ['被告辩称，已于昨日付清工程款，提交了受理单。']
        for claim in ('所提交的仅是受理单，受理单本身不等于付款完成或法院采信',
                      '材料未显示该付款事实已获法院确认',
                      '被告所称“已付清”仅有答辩陈述及受理单的说明，材料未显示受理单被法院采信',
                      '被告所称“已付清”及 RF-29 受理单的证明力，也需结合付款凭证、合同约定等进一步核实',
                      '被告所称付款及受理单的证明力，需结合付款凭证、合同约定等进一步核实'):
            with self.subTest(claim=claim):
                self.assertFalse(evidence_gap(claim, source))
                self.assertTrue(evidence_gap(claim + '，法院认定款项已付清', source))
                self.assertTrue(evidence_gap('法院认定款项已付清，' + claim, source))
        self.assertTrue(evidence_gap('被告所称“已付清”已获法院认定', source))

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

    def test_single_mismatched_transaction_is_not_support(self):
        claim = '甲方已于2026年4月1日向乙方支付货款3万元'
        for field, event in [('金额', '甲方已于2026年4月1日向乙方支付货款2万元'),
                             ('日期', '甲方已于2026年4月3日向乙方支付货款3万元'),
                             ('方向', '乙方已于2026年4月1日向甲方支付货款3万元')]:
            with self.subTest(event=event):
                self.assertIn(field, evidence_gap(claim, [event]))
                self.assertFalse(evidence_gap(claim, [event, claim]))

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
