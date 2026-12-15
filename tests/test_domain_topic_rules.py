"""Exercise second-level topic boundaries with overlapping parent domains."""

import json
import sqlite3
import unittest

from backend import domain_taxonomy as taxonomy


class DomainTopicRulesTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE domain_taxonomy(
            id INTEGER PRIMARY KEY, name TEXT, parent_id INTEGER,
            keywords_json TEXT DEFAULT '[]', sort_order INTEGER DEFAULT 0)""")
        self.parents = {
            self.db.execute("INSERT INTO domain_taxonomy(name) VALUES (?)", (root,)).lastrowid: root
            for root in taxonomy.CHILD_TOPIC_RULES if root != "民事诉讼"
        }

    def paths(self, title, summary=""):
        candidates = taxonomy.rule_child_candidates(self.db, title, summary, self.parents.values())
        return {(self.parents[row["parent_id"]], row["name"]) for row in candidates}

    def test_challenge_procedure_and_independent_suit(self):
        for title in ("案外人执行异议之诉", "申请执行人执行异议之诉", "案外人异议之诉", "许可执行之诉"):
            with self.subTest(title=title):
                self.assertEqual(self.paths(title), {("执行异议与复议", "执行异议之诉")})
        self.assertEqual(self.paths("执行异议审查的范围"), {("强制执行", "执行异议")})
        self.assertEqual(self.paths("案外人执行异议与执行异议之诉的衔接"),
                         {("执行异议与复议", "案外人执行异议"), ("执行异议与复议", "执行异议之诉")})
        self.assertEqual(self.paths("执行行为异议和执行复议"),
                         {("执行异议与复议", "执行行为异议"), ("执行异议与复议", "执行复议")})

    def test_distinct_concepts_do_not_share_a_keyword(self):
        cases = (
            ("第三人能否主张股权代持", "公司法", "股权代持"),
            ("行政复议申请的期限", "行政法", "行政复议"),
            ("融资租赁合同争议", "金融证券", "融资租赁"),
            ("房屋租赁合同纠纷", "房地产", "房屋租赁"),
            ("设备租赁合同到期", "合同法", "租赁合同"),
            ("土地增值税清算", "税务", "土地增值税"),
            ("担保合同效力的认定", "担保合同", "担保效力"),
            ("一般保证的保证期间", "担保合同", "保证责任"),
            ("股权让与式担保", "担保合同", "让与担保"),
            ("股权转让担保", "担保合同", "让与担保"),
            ("股权质押", "担保合同", "质权"),
            ("抵押权的法律适用与司法解释", "担保合同", "抵押权"),
            ("破产司法解释中的管理人责任", "破产法", "管理人履职"),
            ("清算程序中如何申报债权", "破产法", "债权申报与审查"),
            ("管辖权异议的期限", "民事诉讼法", "管辖"),
            ("举证责任分配", "民事诉讼法", "证据与证明"),
        )
        for title, root, child in cases:
            with self.subTest(title=title):
                self.assertEqual(self.paths(title), {(root, child)})
        self.assertEqual(self.paths("土地增值税和增值税的区别"), {("税务", "土地增值税"), ("税务", "增值税")})

    def test_incidental_language_alone_does_not_propose_a_topic(self):
        for text in ("保证人民群众的利益", "当事人自认为有新证据", "第三人申请复议",
                     "依据司法解释确定法律适用", "执行程序中存在争议",
                     "基金管理人履行义务", "银行清算程序", "二审中上诉人已付款"):
            with self.subTest(text=text):
                self.assertFalse(self.paths("实务笔记", text))

    def test_legacy_auto_keywords_require_the_actual_issue(self):
        cases = (
            ("公司法", "股权让与担保", "股权", "股权让与担保的成立"),
            ("税务", "土地增值税", "土地", "土地增值税清算"),
            ("合同法", "民间借贷合同效力", "合同", "民间借贷合同无效"),
            ("税务", "企业重组所得税", "重组", "企业重组税务处理"),
            ("金融证券", "商业汇票与电子凭证监管", "电子凭证", "商业承兑汇票的到期日"),
            ("行政法", "行政允诺与信赖利益保护", "承诺", "行政允诺的效力"),
            ("强制执行", "执行回转", "回转", "执行回转的条件"),
            ("房地产", "土地权属与征收补偿", "土地", "土地使用权的取得"),
            ("房地产", "土地征收与补偿", "补偿", "征地补偿的计算"),
        )
        parent_ids = {name: key for key, name in self.parents.items()}
        for root, name, stale, title in cases:
            with self.subTest(name=name):
                cid = self.db.execute(
                    "INSERT INTO domain_taxonomy(name,parent_id,keywords_json) VALUES (?,?,?)",
                    (name, parent_ids[root], json.dumps([stale]))).lastrowid
                self.assertEqual(taxonomy.classified_children(self.db, 1, title, "", [root]), [cid])
                self.assertFalse(taxonomy.classified_children(self.db, 1, stale + "相关问题", "", [root]))

    def test_unrelated_ai_suggestions_are_not_folded_into_a_broad_topic(self):
        for parent, name in (("公司法", "破产清算"), ("公司法", "实际控制人责任"),
                             ("强制执行", "反担保"), ("强制执行", "电子数据调取"),
                             ("合同法", "职业放贷"), ("合同法", "合同解除通知的效力")):
            with self.subTest(name=name):
                self.assertEqual(taxonomy.canonical_suggestion(name, parent)[0], name)
        self.assertEqual(taxonomy.canonical_suggestion("隐名股东权利", "公司法")[0], "股权代持")
