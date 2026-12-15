"""Focused, anonymous examples for top-level subject matching."""

import unittest

from backend.domain_classification import LEGAL_DOMAINS_V2, _domain_assignment_state, classify_domains


class RootPrecisionTests(unittest.TestCase):
    def classify(self, title, summary="", body=""):
        reasons = {}
        evidence = {}
        result = classify_domains(body, title=title, summary=summary, reasons=reasons, evidence=evidence)
        self.assertEqual(set(reasons), set(LEGAL_DOMAINS_V2).difference(result))
        self.assertEqual(set(evidence), set(result) - {"综合法律"})
        self.assertTrue(all(evidence.values()))
        self.assertEqual(result, classify_domains(body, title=title, summary=summary))
        return result

    def test_explicit_titles_cover_all_builtin_roots(self):
        examples = {
            "建设工程": "实际施工人的工程价款请求",
            "强制执行": "司法拍卖程序中的参与分配",
            "执行异议与复议": "申请执行人执行异议之诉",
            "公司法": "股权代持纠纷",
            "商事仲裁": "仲裁协议的效力",
            "合同法": "普通租赁合同",
            "房地产": "房屋租赁合同",
            "知识产权": "商标侵权认定",
            "劳动法": "劳动仲裁裁决",
            "刑事法律": "刑事拘留的程序",
            "行政法": "行政强制执行程序",
            "金融证券": "融资租赁合同",
            "破产法": "企业破产法",
            "侵权责任": "医疗损害责任",
            "婚姻家事": "离婚后的子女抚养",
            "税务": "土地增值税",
            "刑民交叉": "刑民交叉案件的处理",
            "担保合同": "股权让与担保",
        }
        self.assertEqual(set(examples), set(LEGAL_DOMAINS_V2))
        for root, title in examples.items():
            with self.subTest(root=root):
                self.assertEqual(self.classify(title), [root])

    def test_objection_and_execution_need_distinct_evidence(self):
        text = "申请执行人、被执行人、执行法院与执行标的。案外人主张排除强制执行。"
        for title in ("案外人执行异议之诉", "申请执行人异议之诉", "许可执行之诉", "案外人异议之诉",
                      "执行异议诉讼", "执行异议程序", "执行异议审查", "执行行为异议", "执行标的异议", "追加为被执行人的条件"):
            with self.subTest(title=title):
                self.assertEqual(self.classify(title, text, text * 10), ["执行异议与复议"])
        self.assertCountEqual(self.classify("商品房消费者排除强制执行", text),
                              ["房地产", "执行异议与复议"])
        self.assertCountEqual(self.classify("司法拍卖时的执行异议之诉", text),
                              ["强制执行", "执行异议与复议"])
        self.assertEqual(self.classify("股权代持纠纷", "法院判断股权归属。", text * 10), ["公司法"])
        self.assertCountEqual(self.classify("股权代持与执行异议之诉"), ["公司法", "执行异议与复议"])

    def test_objection_context_does_not_override_stronger_fields(self):
        for term in ("申请执行人异议之诉", "执行标的异议", "追加为被执行人", "申请执行人提起执行异议之诉"):
            with self.subTest(term=term):
                self.assertEqual(self.classify("资料摘录", "", (term + "。") * 6), ["执行异议与复议"])
        self.assertEqual(self.classify("异议复议中的执行标的"), ["执行异议与复议"])
        self.assertEqual(self.classify("强制执行", "旁及执行异议。"), ["强制执行"])
        self.assertEqual(self.classify("资料摘录", "", "执行程序与被执行人。" * 6 + "旁及执行异议。"), ["强制执行"])
        self.assertCountEqual(self.classify("资料摘录", "", "执行标的异议与司法拍卖。" * 6),
                              ["执行异议与复议", "强制执行"])

    def test_guarantee_roles_alone_do_not_break_review_or_establish_a_subject(self):
        for roles in ("保证人和抵押人", "被保证人与保证人", "反担保人、质押人"):
            with self.subTest(roles=roles):
                self.assertEqual(self.classify(roles), ["综合法律"])
                self.assertEqual(self.classify("执行异议之诉", roles, roles * 10), ["执行异议与复议"])
        self.assertEqual(self.classify("保证人与抵押人的保证责任"), ["担保合同"])
        self.assertEqual(self.classify("资料摘录", "保证合同与保证责任。", "背景资料。" * 2000), ["担保合同"])

    def test_share_security_aliases_and_separate_company_issues(self):
        for title in ("股权让与式担保", "股份让与担保", "股权转让担保", "股权质押"):
            with self.subTest(title=title):
                self.assertEqual(self.classify(title), ["担保合同"])
        self.assertCountEqual(self.classify("股权转让与股权转让担保的区别"), ["公司法", "担保合同"])

    def test_title_is_independent_of_body_position_and_document_length(self):
        title = "关于" + "示例" * 25 + "的破产重整问题"
        self.assertEqual(self.classify(title, "", "仲裁庭曾被提及。" + "其他材料。" * 2000), ["破产法"])
        self.assertEqual(self.classify("资料摘录", "", "文中偶尔提到行政许可。"), ["综合法律"])
        self.assertEqual(self.classify("资料摘录", "", "案外人执行异议之诉。"), ["综合法律"])
        self.assertEqual(self.classify("资料摘录", "", "合同解除与违约责任。无效合同的处理。"), ["合同法"])
        self.assertEqual(self.classify("资料摘录", "劳动关系认定及工资支付。"), ["劳动法"])

    def test_citations_signatures_links_and_reading_lists(self):
        body = (
            "作者：建设工程与房地产研究小组\n来源：建设工程研究小组\n"
            "依据《公司法》第十二条、参照《公司法》第十五条。\n"
            "另见 https://example.org/劳动合同/劳动合同 \n"
            "相关阅读：\n刑事辩护与量刑\n" + "司法拍卖与执行和解。" * 10
        )
        self.assertEqual(self.classify("学习材料", "", body), ["综合法律"])
        self.assertEqual(self.classify("《公司法》第十二条解读", "", body), ["公司法"])
        byline = "【作者】建设工程、工程施工、工程价款研究组\n作者简介\n执业领域：劳动争议、劳动合同、工伤认定"
        self.assertEqual(self.classify("学习材料", "", byline), ["综合法律"])
        self.assertEqual(self.classify("学习材料", "", byline + "\n股东出资、抽逃出资与出资义务。"), ["公司法"])

    def test_match_evidence_is_literal_and_only_for_selected_subjects(self):
        evidence = {}
        result = classify_domains("关于破产重整" * 10, title="股权代持法律问题", summary="执行异议之诉与执行复议。",
                                  evidence=evidence)
        self.assertEqual(result, ["公司法", "执行异议与复议"])
        self.assertEqual(evidence, {"公司法": "标题含「股权代持」", "执行异议与复议": "摘要含「执行异议之诉」「执行复议」"})
        evidence = {}
        classify_domains("试验材料", title="建设工程，强制执行，公司法，仲裁庭，合同效力，著作权", evidence=evidence)
        self.assertEqual(len(evidence), 5)

    def test_specialized_statutes_and_distinct_subjects(self):
        self.assertEqual(self.classify("中华人民共和国劳动合同法"), ["劳动法"])
        self.assertEqual(self.classify("劳动争议调解仲裁法", "仲裁申请和仲裁裁决"), ["劳动法"])
        self.assertCountEqual(self.classify("劳动仲裁与商事仲裁的异同"), ["商事仲裁", "劳动法"])
        self.assertCountEqual(self.classify("建设工程合同解除与违约责任"), ["建设工程", "合同法"])
        self.assertCountEqual(self.classify("担保合同效力"), ["担保合同", "合同法"])
        self.assertEqual(self.classify("房地产开发有限公司破产清算"), ["破产法"])
        self.assertEqual(self.classify("建设工程施工合同", "提到破产重整。", "工程质量争议。"), ["建设工程"])

    def test_specific_topic_aliases_only(self):
        self.assertEqual(self.classify("隐名股东的权益"), ["公司法"])
        self.assertEqual(self.classify("专利许可条件"), ["知识产权"])
        self.assertEqual(self.classify("管理人责任与以物抵债"), ["综合法律"])
        self.assertEqual(self.classify("遗产管理人职责"), ["婚姻家事"])
        self.assertEqual(self.classify("私募管理人职责"), ["金融证券"])
        self.assertEqual(self.classify("劳动报酬"), ["综合法律"])
        self.assertEqual(self.classify("合同诈骗罪", "", "合同诈骗罪。" * 15), ["刑事法律"])

    def test_manual_and_exclusion_lists_still_control_the_final_result(self):
        result = _domain_assignment_state("执行异议之诉", manual_domains=["强制执行"],
                                          excluded_auto_domains=["执行异议与复议"])
        self.assertEqual(result, (["强制执行"], ["强制执行"], ["执行异议与复议"]))


if __name__ == "__main__":
    unittest.main()
