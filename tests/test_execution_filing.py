import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.execution_filing import (_execution_hk_document_evidence, _execution_reason_section, _merge_recognized_basis_type, _merge_recognized_payment, _payment_account_from_values,
                                      _payment_account_values, _scanned_identity_category,
                                      _verified_payment_provenance, _verify_recognized_basis_numbers, ai_prompt, classify_material,
                                      execution_is_payment_account_source, extract_facts,
                                      infer_execution_basis_type, merge_execution_basis_type,
                                      merge_execution_payment_account, normalize_execution_payment_account,
                                      preview_folder, restrict_execution_payment_provenance)


class ExecutionFilingTest(unittest.TestCase):
    def test_split_permit_heading_requires_identity_material_and_unique_number_on_same_card(self):
        filename = "主体资格证明.pdf"
        top = "港澳居民  来往内地\n示例甲\n出生日期\nH00000001 07"
        lower = "MAINLAND TRAVEL\n通行证 持证人\n换证次数"
        page = f"{top}\n{lower}"
        matched = _execution_hk_document_evidence(filename, [page], identity_material=True)
        self.assertEqual([(kind, number) for kind, number, _ in matched], [("港澳居民来往内地通行证", "H00000001")])
        self.assertEqual(_execution_hk_document_evidence(filename, [page]), [])
        self.assertEqual(_execution_hk_document_evidence(filename, [top, lower], identity_material=True), [])
        ambiguous = f"{page}\nH00000002"
        self.assertEqual(_execution_hk_document_evidence(filename, [ambiguous], identity_material=True), [])

    def test_material_classification_keeps_basis_separate(self):
        for name, expected in (
            ("强制执行申请书.docx", "execution_application"),
            ("生效证明.pdf", "effectiveness_proof"),
            ("民事判决书.pdf", "enforcement_basis"),
            ("被执行人财产线索.pdf", "property_clues"),
            ("续封裁定及清单_20260101.pdf", "property_clues"),
            ("扫描_001.pdf", "other"),
            ("通知函.pdf", "other"),
            ("授权委托书.pdf", "authority"),
            ("撤回执行申请书.pdf", "other"),
            ("恢复执行申请书.pdf", "other"),
            ("追加被执行人申请书.pdf", "other"),
        ):
            with self.subTest(name=name):
                self.assertEqual(classify_material(name), expected)

    def test_payment_bank_strips_province_form_caption_but_keeps_bank_branch_location(self):
        for prefix in ("广东省省（自治区）", "广东省（自治区）", "广东 省（自治区）", "广东省省（自洽区）"):
            with self.subTest(prefix=prefix):
                account = normalize_execution_payment_account({"bank_name": prefix + "中国建设银行股份有限公司东莞大朗支行"})
                self.assertEqual(account["bank_name"], "中国建设银行股份有限公司东莞大朗支行")
        name = "示例农村商业银行股份有限公司广东城区支行"
        self.assertEqual(normalize_execution_payment_account({"bank_name": name})["bank_name"], name)

    def test_property_clues_are_determined_from_the_ruling_and_not_background_facts(self):
        ruling = "示例人民法院\n民 事 裁 定 书\n本院审查后认为申请符合条件。\n裁定如下：\n一、继续查封附件所列财产。"
        previous = "示例人民法院\n民事判决书\n当事人此前申请继续查封，裁定如下：继续查封附件财产。\n判决如下：支付款项。"
        notice = "通知函\n后续将依法处理已查封的财产。\n请在指定时间提交财产线索。"
        self.assertEqual(classify_material("附件一.pdf", ruling), "property_clues")
        self.assertEqual(classify_material("民事裁定书.pdf", ruling), "property_clues")
        self.assertEqual(classify_material("民事判决书.pdf", previous), "enforcement_basis")
        self.assertEqual(classify_material("扫描_001.pdf", notice), "other")

    def test_payment_material_distinguishes_account_source_and_ready_confirmation(self):
        account_lines = "户 名：示例公司\n银行账户号码：０００１ ０００２ ０００３\n开户银行：示例银行示例支行"
        self.assertEqual(classify_material("附件.png", account_lines), "payment_account_source")
        self.assertEqual(classify_material("收款账户资料.png"), "payment_account_source")
        self.assertEqual(classify_material("收款账户确认书待签.pdf"), "payment_account_source")
        self.assertEqual(classify_material("收款账户确认书.pdf", account_lines), "payment_account_confirmation")
        self.assertEqual(classify_material("财产线索.pdf", account_lines), "property_clues")
        self.assertTrue(execution_is_payment_account_source({"category": "other", "payment_account_source": True}))
        self.assertTrue(execution_is_payment_account_source({"category": "payment_account_confirmation"}))

    def test_fee_account_table_preserves_cells_and_leading_zeroes(self):
        text = (
            "诉讼费退款账户确认书\n"
            "| **银行户名** | **示例公司** |\n"
            "| 退款银行账户号码 | ０００１ ０００２ ０００３ |\n"
            "| 退款开户银行全称 | 示例银行示例支行 |\n"
            "| 备注 | 供退费用途 |"
        )
        self.assertEqual(classify_material("附件.pdf", text), "payment_account_source")
        account = _payment_account_from_values(_payment_account_values(text))
        self.assertEqual((account["holder"], account["account_number"], account["bank_name"]),
                         ("示例公司", "000100020003", "示例银行示例支行"))
        masked = text.replace("０００１", "****")
        self.assertIsNone(_payment_account_from_values(_payment_account_values(masked)))

    def test_fee_account_table_rejoins_adjacent_wrapped_cells(self):
        text = (
            "诉讼费退费账户确认书\n"
            "案号：（2026）示01民终2号\n"
            "收款人 示例纺织贸易 收款账 000112223333\n"
            "有限公司 号 44445555\n"
            "开户行 名称 示例省省(自治区) 示例银行 示例支行\n"
            "银行联行 777788889999\n"
            "说明: 请以收款人 核对后提交的账户信息为准。"
        )
        account = _payment_account_from_values(_payment_account_values(text))
        self.assertEqual((account["holder"], account["account_number"], account["bank_name"]),
                         ("示例纺织贸易有限公司", "00011222333344445555", "示例银行示例支行"))
        masked = text.replace("000112223333", "****12223333")
        self.assertIsNone(_payment_account_from_values(_payment_account_values(masked)))

    def test_unnamed_scans_use_document_heading_and_leave_body_references_unclassified(self):
        for text, expected in (
            ("示例市人民法院\n民 事 判 决 书\n（2026）示01民初2号", "enforcement_basis"),
            ("示例市人民法院\n法律文书生效证明\n本案判决已发生法律效力", "effectiveness_proof"),
            ("强制执行申请书\n申请执行人：示例公司", "execution_application"),
            ("授 权 委 托 书\n委托人：示例公司", "authority"),
            ("通知\n请提交授权委托书及身份资料。", "other"),
        ):
            with self.subTest(text=text):
                self.assertEqual(classify_material("扫描_001.pdf", text), expected)

    def test_scanned_identity_uses_document_number_and_current_role(self):
        text = "中华人民共和国居民身份证\n姓名：示例甲\n公民身份号码：990000199001010050"
        owner = {"name": "示例甲", "document_number": "990000199001010050"}
        same_name = {**owner, "document_number": "990000199001010066"}
        self.assertEqual(_scanned_identity_category(text, {"applicants": [owner]}), "identity")
        self.assertEqual(_scanned_identity_category(text, {"applicants": [same_name], "agents": [owner]}), "agent_identity")
        self.assertEqual(_scanned_identity_category(text, {"applicants": [same_name], "respondents": [owner]}), "other")

    def test_payment_automation_requires_a_literal_account_for_the_current_applicant(self):
        source = {"name": "附件一.pdf", "path": "/tmp/附件一.pdf", "size_bytes": 100, "mtime_ns": 123}
        native = "执行案款收款账户确认书\n户名：示例公司\n收款账号：000100020003\n开户行：示例银行支行"
        provenance = _verified_payment_provenance(source, native)
        self.assertTrue(provenance["source_verified"])
        self.assertFalse(_verified_payment_provenance(source, native.replace("000100020003", "****0003")))
        self.assertFalse(_verified_payment_provenance(source, native.replace("执行案款收款账户确认书\n", "")))
        for title in ("收款账户信息", "收款账户资料", "收款信息"):
            with self.subTest(title=title):
                self.assertTrue(_verified_payment_provenance(source, native.replace("执行案款收款账户确认书", title)))
                self.assertTrue(_verified_payment_provenance({**source, "name": title + ".pdf"}, native.split("\n", 1)[1]))
        self.assertFalse(_verified_payment_provenance({**source, "name": "银行卡资料.pdf"}, native.split("\n", 1)[1]))
        fee_title = "诉讼费退费账户确认书（示例公司）.pdf"
        self.assertEqual(classify_material(fee_title), "payment_account_source")
        self.assertEqual(classify_material("扫描_002.pdf", native.replace("执行案款收款账户确认书", fee_title[:-4])), "payment_account_source")
        self.assertFalse(_verified_payment_provenance(dict(source, name=fee_title), native))

        stored = {"applicants": [{"name": "示例公司", "document_number": "000000000000000001"}]}
        account = {"holder": "示例公司", "account_number": "000100020003", "bank_name": "示例银行支行", "contact_phone": ""}
        candidate = {**account, **provenance, "fee_only": False, "source_name": source["name"]}
        fee = {**account, "account_number": "000100020004", "fee_only": True, "source_name": fee_title}
        _merge_recognized_payment(stored, [fee, candidate], False, [])
        verified = stored["payment_account"]
        self.assertEqual(verified["account_number"], account["account_number"])
        self.assertTrue(verified["source_verified"])
        self.assertEqual(verified["source_applicant_document_number"], "000000000000000001")

        unchanged = merge_execution_payment_account(verified, account)
        self.assertTrue(unchanged["source_verified"])
        self.assertNotIn("source_verified", merge_execution_payment_account(verified, {**verified, "account_number": "123456"}))
        self.assertNotIn("source_verified", merge_execution_payment_account({}, verified))
        restrictees = ("另一示例公司", {"name": "示例公司", "document_number": "000000000000000002"})
        for applicant in restrictees:
            edited = {**stored, "applicants": [applicant]}
            restrict_execution_payment_provenance(edited)
            self.assertNotIn("source_verified", edited["payment_account"])
        wrong_holder_id = _verified_payment_provenance(source, native + "\n收款人证件号码：000000000000000002")
        wrong_source = {**stored, "payment_account": {}}
        _merge_recognized_payment(wrong_source, [{**candidate, **wrong_holder_id}], False, [])
        self.assertTrue(wrong_source["payment_account_source_conflict"])
        self.assertNotIn("source_verified", wrong_source["payment_account"])

        fee_task = {"applicants": ["示例公司"]}
        _merge_recognized_payment(fee_task, [fee], False, [])
        self.assertEqual(fee_task["payment_account"]["account_number"], fee["account_number"])
        self.assertNotIn("source_verified", fee_task["payment_account"])
        other_task = {"applicants": ["另一示例公司"]}
        _merge_recognized_payment(other_task, [fee], False, [])
        self.assertNotIn("payment_account", other_task)
        self.assertTrue(other_task["payment_account_source_conflict"])

        _merge_recognized_payment(stored, [candidate], True, [])
        self.assertTrue(stored["payment_account_source_conflict"])
        self.assertNotIn("source_verified", stored["payment_account"])

    def test_payment_account_normalization_keeps_leading_zero_and_rejects_masked_confirmation(self):
        fields = {"holder": "示例公司", "account_number": "０００１-０００２-０００３", "bank_name": "示例支行",
                  "contact_phone": "１３８００００００００", "confirmed": True, "source_name": "/private/accounts/example.png"}
        normalized = normalize_execution_payment_account(fields)
        self.assertTrue(normalized["confirmed"])
        self.assertEqual(normalized["account_number"], "000100020003")
        self.assertEqual(normalized["source_name"], "example.png")
        self.assertFalse(normalize_execution_payment_account(dict(fields, account_number="****1234"))["confirmed"])
        self.assertFalse(normalize_execution_payment_account(dict(fields, confirmed="true"))["confirmed"])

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

    def test_recovers_legacy_civil_basis_only_from_the_relevant_case_number(self):
        original = {"basis_number": "（２０２５） 粤０１ 民初 １２ 号"}
        cases = (
            ({**original}, "民商"),
            ({"basis_document_number": "（2026）最高法民再2号"}, "民商"),
            ({**original, "basis_document_number": "（2026）粤01民终2号"}, "民商"),
            ({**original, "basis_document_number": "（2026）粤01执异2号"}, ""),
            ({**original, "basis_document_number": "（2026）粤01刑终2号"}, ""),
            ({**original, "basis_document_number": "（2026）粤01行终2号"}, ""),
            ({**original, "basis_document_number": "（2026）示仲裁字第2号"}, ""),
            ({**original, "basis_document_number": "另见（2026）粤01民终2号"}, ""),
            ({**original, "basis_type_conflict": True}, ""),
            ({**original, "basis_document_number_unresolved": True}, ""),
        )
        for facts, expected in cases:
            with self.subTest(facts=facts):
                self.assertEqual(infer_execution_basis_type(facts), expected)

    def test_uses_effective_decision_heading_over_unrelated_citations_and_attachments(self):
        facts = {"basis_number": "（2025）粤01民初12号", "basis_document_number": "（2026）粤01民终2号"}
        documents = [
            {"name": "申请书.docx", "category": "execution_application", "text": "执行申请书\n另案曾有刑事判决书。"},
            {"name": "扫描_一.pdf", "category": "enforcement_basis", "text": (
                "示例市人民法院\n刑事判决书\n（2026）粤01刑终2号\n曾参考（2026）粤01民终2号。")},
            {"name": "扫描_二.pdf", "category": "enforcement_basis", "text": (
                "示例市人民法院\n民 事 判 决 书\n案号：（2026）粤01民终2号\n维持原判。")},
        ]
        sources, notes = {}, []
        _merge_recognized_basis_type(facts, documents, sources, notes)
        self.assertEqual(facts["basis_type"], "民商")
        self.assertTrue(facts["basis_type_inferred"])
        self.assertEqual(sources["basis_type"], {"document": "扫描_二.pdf", "excerpt": "民 事 判 决 书"})
        self.assertFalse(notes)

    def test_respects_unsupported_basis_and_conflicting_evidence(self):
        for title, category in (("仲裁裁决书", "仲裁"), ("公证债权文书", "公证"), ("行政判决书", "行政")):
            with self.subTest(title=title):
                facts = {"basis_number": "（2025）粤01民初12号"}
                source = {"name": "扫描.pdf", "category": "other", "text": f"示例机构\n{title}\n决定内容。"}
                _merge_recognized_basis_type(facts, [source], {}, [])
                self.assertEqual(facts["basis_type"], category)
        facts = {"basis_document_number": "（2026）粤01民初2号", "basis_type": "民商", "basis_type_inferred": True}
        notes = []
        source = {"name": "扫描.pdf", "category": "enforcement_basis", "text": (
            "示例市人民法院\n民事判决书\n（2026）粤01民初2号\n案由：申请执行人执行异议之诉")}
        _merge_recognized_basis_type(facts, [source], {}, notes)
        self.assertNotIn("basis_type", facts)
        self.assertTrue(facts["basis_type_conflict"])
        self.assertIn("存在冲突", notes[0])
        self.assertEqual(infer_execution_basis_type(facts), "")
        merge_execution_basis_type(facts, {"basis_type": "执行异议"})
        self.assertNotIn("basis_type_conflict", facts)

    def test_domestic_arbitration_uses_effective_award_and_issuer(self):
        number = "（2025）穗仲案字第0017号"
        award = {"name": "裁决书.pdf", "category": "enforcement_basis",
                 "text": "广 州 仲 裁 委 员 会\nArbitration Commission\n仲 裁 裁 决 书\n（2025）穗仲案字第 0017 号"}
        other = {"name": "另案.pdf", "category": "enforcement_basis",
                 "text": "示例人民法院\n民事判决书\n（2024）粤01民初8号"}
        facts, sources, notes = {"basis_document_number": number}, {}, []
        _merge_recognized_basis_type(facts, [other, award], sources, notes)
        self.assertEqual(facts["basis_type"], "国内仲裁")
        self.assertEqual(facts["basis_issuer"], "广州仲裁委员会")
        self.assertEqual(sources["basis_type"]["document"], award["name"])
        self.assertIn("仲 裁 委 员 会", sources["basis_type"]["excerpt"])
        self.assertFalse(notes)
        facts = {"basis_document_number": "（2024）粤01民初8号"}
        _merge_recognized_basis_type(facts, [other, award], {}, [])
        self.assertEqual(facts["basis_type"], "民商")
        self.assertNotIn("basis_issuer", facts)

    def test_recovers_only_a_unique_award_number_from_the_heading(self):
        text = "广州仲裁委员会\n裁 决 书\n仲裁案号：（2025）穗仲案字第0017号"
        doc = {"name": "扫描.pdf", "category": classify_material("扫描.pdf", text), "text": text}
        self.assertEqual(doc["category"], "enforcement_basis")
        proposed = {"basis_number": "（2025）穗仲案字第0017号"}
        _verify_recognized_basis_numbers(proposed, {}, [doc], [])
        self.assertNotIn("basis_number", proposed)
        self.assertEqual(proposed["basis_document_number"], "（2025）穗仲案字第0017号")
        another = {**doc, "text": text.replace("0017", "0018")}
        ambiguous = {}
        _verify_recognized_basis_numbers(ambiguous, {}, [doc, another], [])
        self.assertNotIn("basis_document_number", ambiguous)
        conflicting = {"basis_document_number": proposed["basis_document_number"], "basis_issuer": "北京仲裁委员会"}
        _merge_recognized_basis_type(conflicting, [doc], {}, [])
        self.assertTrue(conflicting["basis_type_conflict"])
        self.assertNotIn("basis_type", conflicting)

    def test_domestic_arbitration_labels_and_conservative_legacy_inference(self):
        from backend.execution_court import execution_draft_facts
        facts = {}
        _merge_recognized_basis_type(facts, [{"category": "execution_application",
                                              "text": "执行依据类别：国内仲裁"}], {}, [])
        self.assertEqual(facts["basis_type"], "国内仲裁")
        old = {"basis_document_number": "（２０２５） 佛仲字第 ００１８ 号", "basis_issuer": "佛 ⼭ 仲裁委员会",
               "basis_type": "仲裁", "basis_type_inferred": True}
        self.assertEqual(execution_draft_facts(old)["basis_type"], "国内仲裁")
        self.assertEqual(old["basis_type"], "仲裁")
        for change in ({"basis_type_inferred": False}, {"basis_type_conflict": True},
                       {"basis_document_number_unresolved": True}, {"basis_issuer": "香港国际仲裁中心"},
                       {"basis_issuer": "示例市劳动人事争议仲裁委员会"}, {"basis_issuer": ""},
                       {"basis_document_number": "（2025）粤01民初123号"}):
            with self.subTest(change=change):
                self.assertNotEqual(execution_draft_facts({**old, **change})["basis_type"], "国内仲裁")
        merge_execution_basis_type(old, {"basis_type": "国内仲裁"})
        self.assertTrue(old["basis_type_inferred"])
        merge_execution_basis_type(old, {"basis_type": "国内仲裁", "basis_issuer": "香港国际仲裁中心"})
        self.assertNotIn("basis_type", old)

    def test_execution_reason_heading_formats_and_footer_boundaries(self):
        body = "所列款项未履行。\n\n申请执行人请求依法执行。"
        for heading, closing in (("## **事实与理由：**", "\n**此 致**"),
                                 ("【事实及理由】", "\n此\n致"),
                                 ("二、事 实 与\n理 由：", " 此致示例市人民法院"),
                                 ("**事实与理由**：", "\n申请执行人（盖章）"),
                                 ("事\u00a0实\u3000和\u3000理\u200b由:", "\n此 致\n示例法院")):
            with self.subTest(heading=heading):
                text = f"请求事项：给付。\n{heading}\n{body}{closing}\n［无法辨认］"
                self.assertEqual(_execution_reason_section(text)[0], body)
        for text in ("请另见事实与理由：不应采纳。", "事实与理由：甲。\n事实与理由：乙。", "事实与理由：\n此致"):
            self.assertFalse(_execution_reason_section(text)[0])
    def test_basis_projection_is_not_a_manual_choice_and_expires_when_number_changes(self):
        facts = {"basis_number": "（2025）粤01民初12号"}
        merge_execution_basis_type(facts, {"basis_type": "民商"})
        self.assertNotIn("basis_type", facts)
        facts.update(basis_type="民商", basis_type_inferred=True)
        merge_execution_basis_type(facts, {"basis_type": "民商", "basis_document_number": "（2026）粤01执异2号"})
        self.assertNotIn("basis_type", facts)
        self.assertNotIn("basis_type_inferred", facts)
        facts["basis_type"] = "仲裁"
        _merge_recognized_basis_type(facts, [{"name": "新表.docx", "category": "execution_application",
                                             "text": "执行依据类别：民商"}], {}, [])
        self.assertEqual(facts["basis_type"], "仲裁")

    def test_explicit_docket_labels_take_precedence_and_unread_numbers_do_not_propagate(self):
        application = {"name": "申请书.docx", "category": "execution_application", "text": (
            "执行申请书\n原审案号： （2025） 川01民初100号\n执行依据文号：（2026）川01民终20号")}
        recognized = {"basis_number": "（2026）川01民终20号", "basis_document_number": "（2025）川01民初100号"}
        _verify_recognized_basis_numbers(recognized, extract_facts([application]), [application], [])
        self.assertEqual(recognized["basis_number"], "（2025） 川01民初100号")
        self.assertEqual(recognized["basis_document_number"], "（2026）川01民终20号")

        decision = {"name": "判决书.pdf", "category": "enforcement_basis", "text": (
            "民事判决书\n（2026）川01民终20号\n原审案号为（2025）川01民初100号。")}
        recognized["basis_document_number"] = "（2026）川01民终99号"
        notes = []
        self.assertTrue(_verify_recognized_basis_numbers(recognized, extract_facts([decision]), [decision], notes))
        self.assertNotIn("basis_document_number", recognized)
        self.assertIn("执行依据文书文号", notes[0])
        facts = {"basis_number": recognized["basis_number"], "basis_document_number_unresolved": True}
        merge_execution_basis_type(facts, {"basis_document_number": "（2026）川01民终20号"})
        self.assertNotIn("basis_document_number_unresolved", facts)

    def test_selected_terminal_judgment_recovers_missing_effective_reference(self):
        first = {"name": "一审.pdf", "category": "enforcement_basis", "text": "民事判决书\n（2025）川0101民初13号"}
        final = {"name": "二审.pdf", "category": "enforcement_basis", "text": (
            "民事判决书\n（2026）川01民终20号\n本判决为终审判决。")}
        other = {**final, "name": "另一终审.pdf", "text": final["text"].replace("民终20号", "民终21号")}
        original = {"basis_number": "（2025）川0101民初13号"}
        recognized = dict(original)
        self.assertFalse(_verify_recognized_basis_numbers(recognized, {}, [first, final], []))
        self.assertEqual(recognized["basis_document_number"], "(2026)川01民终20号")
        self.assertEqual(recognized["field_sources"]["basis_document_number"]["document"], "二审.pdf")
        self.assertEqual(recognized["basis_number"], original["basis_number"])
        recognized = dict(original)
        self.assertTrue(_verify_recognized_basis_numbers(recognized, {}, [first, final, other], []))
        self.assertNotIn("basis_document_number", recognized)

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
