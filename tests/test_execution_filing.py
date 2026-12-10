import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.execution_filing import ai_prompt, classify_material, extract_facts, preview_folder


class ExecutionFilingTest(unittest.TestCase):
    def test_material_classification_keeps_basis_separate(self):
        for name, expected in (
            ("强制执行申请书.docx", "execution_application"),
            ("生效证明.pdf", "effectiveness_proof"),
            ("民事判决书.pdf", "enforcement_basis"),
            ("被执行人财产线索.pdf", "property_clues"),
            ("授权委托书.pdf", "authority"),
            ("撤回执行申请书.pdf", "other"),
            ("恢复执行申请书.pdf", "other"),
            ("追加被执行人申请书.pdf", "other"),
        ):
            with self.subTest(name=name):
                self.assertEqual(classify_material(name), expected)

    def test_explicit_application_fields_and_sources(self):
        document = {"name": "执行申请书.docx", "category": "execution_application", "text": (
            "执行申请书\n申请执行人：示例甲公司，住所地甲地\n被执行人：示例乙，住所地乙地\n"
            "原审案号：（2025）示01民初1号\n执行依据文号：（2026）示民终2号\n执行请求：\n1. 支付款项。\n2. 承担费用。\n"
            "事实与理由：内容。\n此致\n示例市人民法院\n申请执行人：代理人签名"
        )}
        facts = extract_facts([document])
        self.assertEqual(facts["applicants"], ["示例甲公司"])
        self.assertEqual(facts["respondents"], ["示例乙"])
        self.assertEqual(facts["request"], "1. 支付款项。\n2. 承担费用。")
        self.assertEqual(facts["court_name"], "示例市人民法院")
        self.assertEqual(facts["basis_number"], "（2025）示01民初1号")
        self.assertEqual(facts["basis_document_number"], "（2026）示民终2号")
        self.assertEqual(facts["sources"]["basis_number"]["document"], document["name"])

    def test_preview_points_scanned_materials_to_enhanced_recognition(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "执行申请书.pdf").write_bytes(b"scan")
            with patch("backend.execution_filing._read_text", return_value=""):
                result = preview_folder(directory)
        self.assertTrue(any("Stella AI 增强识别" in warning for warning in result["warnings"]))
        self.assertFalse(any("不支持 OCR" in warning for warning in result["warnings"]))

    def test_no_inference_from_judgment_or_ambiguous_amount(self):
        facts = extract_facts([{"name": "判决书.pdf", "category": "enforcement_basis", "text":
                                "原告：甲\n被告：乙\n判决支付一万元\n此致\n某人民法院"}])
        self.assertEqual(facts["applicants"], [])
        self.assertEqual(facts["court_name"], "")
        self.assertNotIn("amount", facts)
        prompt = ai_prompt([{"name": "判决书.pdf", "category": "enforcement_basis", "text": "原告：甲"}])
        self.assertIn("不要将原审诉讼身份直接当成执行身份", prompt[1]["content"])
        self.assertIn("判决书.pdf", prompt[1]["content"])

    def test_conflicts_preserve_candidates_and_leave_fields_empty(self):
        docs = [{"name": name, "category": "execution_application", "text": text} for name, text in (
            ("甲.docx", "申请执行人：甲公司\n执行请求：支付100元\n事实和理由：甲\n此致\n甲市人民法院"),
            ("乙.docx", "申请执行人：乙公司\n执行请求：支付200元\n事实和理由：乙\n此致\n乙市人民法院"),
        )]
        facts = extract_facts(docs)
        self.assertEqual(facts["applicants"], [])
        self.assertEqual(facts["request"], "")
        self.assertEqual(facts["court_name"], "")
        self.assertEqual({row["source"]["document"] for row in facts["conflicts"]["court_name"]}, {"甲.docx", "乙.docx"})
        self.assertTrue(facts["review_notes"])

    def test_ambiguous_party_requires_review_and_facts_stop_request(self):
        facts = extract_facts([{"name": "申请书.docx", "category": "execution_application", "text":
            "申请执行人：张三等人\n被执行人：李某某\n执行请求：支付100元\n事实和理由：不应包含在请求中"}])
        self.assertEqual(facts["applicants"], [])
        self.assertEqual(facts["respondents"], [])
        self.assertEqual(facts["request"], "支付100元")
        self.assertEqual(len(facts["review_notes"]), 2)

    def test_identity_details_are_not_treated_as_names(self):
        text = ("申请执行人：张三 身份证号：990000199001010050\n"
                "被执行人：李四（身份证号：990000199001010066，住址：示例地）\n"
                "执行请求：支付款项\n事实和理由：示例")
        facts = extract_facts([{"name": "申请书.docx", "category": "execution_application", "text": text}])
        self.assertEqual(facts["applicants"], [])
        self.assertEqual(facts["respondents"], [])
        self.assertTrue(any("张三 身份证号：990000199001010050" in note for note in facts["review_notes"]))
        self.assertTrue(any("李四（身份证号：990000199001010066，住址：示例地）" in note for note in facts["review_notes"]))

    def test_ambiguous_party_does_not_leave_a_partial_list(self):
        facts = extract_facts([{"name": "申请书.docx", "category": "execution_application", "text":
            "申请执行人：示例甲公司\n申请执行人：张三等人\n被执行人：示例乙公司\n执行请求：支付款项"}])
        self.assertEqual(facts["applicants"], [])
        self.assertEqual(facts["respondents"], ["示例乙公司"])
        self.assertEqual(facts["unresolved"]["applicants"][0]["value"], ["示例甲公司"])
        self.assertTrue(any("张三等人" in note for note in facts["review_notes"]))


if __name__ == "__main__":
    unittest.main()
