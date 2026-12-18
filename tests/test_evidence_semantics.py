"""Evidence type checks only remove unwarranted certainty."""
import unittest

from backend.evidence_semantics import court_reason_gap, evidence_gap, quote_context


class EvidenceSemanticsTests(unittest.TestCase):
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

    def test_excerpt_uses_its_own_sentence_and_retains_other_occurrences(self):
        phrase = '甲已支付全部货款'
        claim = '法院认定' + phrase
        first = '原告诉称，' + phrase
        finding = '本院查明，' + phrase
        self.assertTrue(evidence_gap(claim, [quote_context(phrase, '法院查明，另有一笔款项。' + first)]))
        self.assertFalse(evidence_gap(claim, [quote_context(phrase, first + '。' + finding)]))
        self.assertTrue(evidence_gap(claim, [quote_context(phrase, first.replace('支付', '支\n付'))]))
