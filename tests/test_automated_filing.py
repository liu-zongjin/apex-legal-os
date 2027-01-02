import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from backend import automated_filing as filing


class AutomatedFilingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.connections = []
        self.root = Path(self.temp.name) / "网上立案"
        self.root.mkdir()
        for filename in (
            "民事起诉状.pdf", "证据目录.pdf", "买卖合同及对账单.pdf", "原告营业执照.pdf",
            "送达地址确认书.pdf", "授权委托书.pdf", "律师执业证.pdf", "律师事务所函.pdf", "代理人身份证.pdf",
        ):
            (self.root / filename).write_bytes(b"%PDF-1.7\nexample")

    def tearDown(self):
        for conn in self.connections:
            conn.close()
        self.temp.cleanup()

    def test_scan_maps_common_filing_materials(self):
        root, materials, facts, warnings = filing._scan_folder(str(self.root))
        self.assertEqual(root, self.root.resolve())
        mapping = {item["name"]: item["category"] for item in materials}
        self.assertEqual(mapping["民事起诉状.pdf"], "complaint")
        self.assertEqual(mapping["证据目录.pdf"], "evidence_index")
        self.assertEqual(mapping["送达地址确认书.pdf"], "service_address")
        self.assertEqual(mapping["律师事务所函.pdf"], "law_firm_letter")
        self.assertEqual(facts["court_name"], "")
        self.assertIn("未能从起诉状提取文字；请在确认页补充或核对立案信息", warnings)

    def test_ocr_readiness_requires_named_rows_not_unnamed_defaults(self):
        facts = {"party_details": {
            "plaintiffs": [{"name": "示丆某", "document_number": "919999000000000002"}],
            "defendants": [{"name": "乙", "document_number": "990000199001010050"}],
            "third_parties": [],
        }}
        unnamed_defaults = [
            {"id": "p-1", "ssdw": filing.PARTY_ROLE_CODES["plaintiffs"], "dwmc": "", "zzhm": ""},
            {"id": "p-2", "ssdw": filing.PARTY_ROLE_CODES["defendants"], "xm": "", "zjhm": ""},
        ]
        self.assertFalse(filing._official_autofill_covers_local_parties(unnamed_defaults, facts))
        self.assertTrue(filing._official_autofill_covers_local_parties(unnamed_defaults + [
            {"id": "ocr-1", "dwmc": "示丆某", "zzhm": ""},
            {"id": "ocr-2", "xm": "乙", "zjhm": ""},
        ], facts))

    def test_proven_organisation_ocr_fast_path_requires_complete_unique_evidence(self):
        party = {"name": "示例街道菉塘村集体经济组织", "identity_type": "legal_entity",
                 "document_number": "919999000000000002", "address": "示例街道菉塘村85号",
                 "legal_representative": {"name": "示例代表"}}
        facts = {"party_details": {"third_parties": [party], "defendants": [{"name": "示例乙"}]}}
        row = {"id": "org", "ssdw": filing.PARTY_ROLE_CODES["third_parties"],
               "dwmc": "示例街道塘村集体经济组织", "dwzsd": "示例街道塘村85号", "fddbrxm": "示例代表"}
        other = {"id": "person", "xm": "示例乙", "ssdw": filing.PARTY_ROLE_CODES["defendants"]}
        self.assertEqual(len(filing._complete_proven_ocr_matches([row, other], facts)), 2)
        for changed in (
            {**row, "fddbrxm": "另一个代表"}, {**row, "dwzsd": "不同地址"},
            {**row, "ssdw": filing.PARTY_ROLE_CODES["plaintiffs"]}, {**row, "zzhm": "OTHER"},
            {**row, "id": ""},
        ):
            self.assertFalse(filing._complete_proven_ocr_matches([changed, other], facts))
        self.assertFalse(filing._complete_proven_ocr_matches([row], facts))
        self.assertFalse(filing._complete_proven_ocr_matches([row, {**row, "id": "duplicate"}, other], facts))
        self.assertFalse(filing._complete_proven_ocr_matches([row, {**other, "id": "org"}], facts))

    def test_entity_material_alias_maps_to_identity(self):
        self.assertEqual(filing._classify("原告主体资料.pdf"), "identity")
        self.assertEqual(filing._classify("26年周律师执业证.pdf"), "lawyer_certificate")

    def test_authority_agent_names_keeps_every_authorized_lawyer(self):
        text = "受委托人：示丂某律师，联系电话：18900001242。\n受委托人：示丁某律师，联系电话：18600001011。"
        self.assertEqual(filing._authority_agent_names(text), ["示丂某", "示丁某"])
        self.assertEqual(filing._authority_agent_names("受委托人：ABE，联系电话：18900001242。", {"示丂某": {"mobile": "18900001242"}}), ["示丂某"])

    def test_dedupe_parties_and_nested_official_detail(self):
        parties = filing._dedupe_parties([
            {"name": "示丈某", "document_number": "990000199001010180", "address": ""},
            {"name": "示三某", "document_number": "990000199001010180", "address": "湛江市"},
        ])
        self.assertEqual(len(parties), 1)
        self.assertEqual(parties[0]["address"], "湛江市")
        layy, official_parties, agents, materials = filing._filing_detail_sections({
            "layyxq": {"layy": {"id": "draft-1"}, "dsrs": [{"id": "party-1"}],
                       "dlrs": [{"id": "agent-1"}], "sscls": [{"id": "material-1"}]}
        })
        self.assertEqual(layy["id"], "draft-1")
        self.assertEqual([item["id"] for item in official_parties], ["party-1"])
        self.assertEqual([item["id"] for item in agents], ["agent-1"])
        self.assertEqual([item["id"] for item in materials], ["material-1"])

    def test_party_match_reuses_delayed_official_placeholder(self):
        placeholder = {"id": "placeholder-1", "ssdw": filing.PARTY_ROLE_CODES["plaintiffs"],
                       "dwmc": "示丆某", "dsrlx": "1501_000011-3", "zzhm": ""}
        matched = filing._match_official_party(
            [placeholder], filing.PARTY_ROLE_CODES["plaintiffs"], "示丆某", "919999000000000002",
        )
        self.assertEqual(matched["id"], "placeholder-1")

    def test_party_match_does_not_overwrite_a_different_named_ocr_card(self):
        existing = [{
            "id": "ocr-1", "ssdw": filing.PARTY_ROLE_CODES["third_parties"],
            "dwmc": "近似但不同的组织", "dsrlx": "1501_000011-3", "zzhm": "",
        }]
        matched = filing._match_official_party(
            existing, filing.PARTY_ROLE_CODES["third_parties"], "另一家确认组织", "919999000000000002",
        )
        self.assertIsNone(matched)

    def test_one_character_ocr_variant_requires_name_and_address_proof(self):
        placeholder = {
            "ssdw": filing.PARTY_ROLE_CODES["third_parties"], "dwmc": "甲市示范路组织",
            "dwzsd": "甲市示范街100号", "zzhm": "",
        }
        real = {
            "ssdw": filing.PARTY_ROLE_CODES["third_parties"], "dwmc": "甲市示范路组织甲",
            "dwzsd": "甲市示范街100号甲", "zzhm": "919999000000000002",
        }
        self.assertTrue(filing._same_named_or_proven_ocr_variant(placeholder, real))
        self.assertFalse(filing._same_named_or_proven_ocr_variant(
            placeholder, {**real, "dwzsd": "完全不同地址"},
        ))

    def test_party_match_reuses_foreign_role_row_by_document(self):
        # A Court Online draft may report a party under a different `ssdw`
        # value (or none) than the role code this client sent.  The document
        # number is globally unique, so the client must reuse that row instead
        # of POSTing a second copy of the same party.
        existing = [
            {"id": "row-1", "ssdw": "", "dwmc": "虚构示例企业丏有限公司", "dsrlx": "1501_000011-2", "zzhm": "919999000000000007"},
        ]
        matched = filing._match_official_party(
            existing, filing.PARTY_ROLE_CODES["plaintiffs"],
            "虚构示例企业丏有限公司", "919999000000000007",
        )
        self.assertEqual(matched["id"], "row-1")

    def test_party_match_reuses_empty_foreign_placeholder_by_name(self):
        existing = [{"id": "ph", "ssdw": "", "xm": "示三某", "zjhm": ""}]
        matched = filing._match_official_party(
            existing, filing.PARTY_ROLE_CODES["defendants"], "示三某", "990000199001010180",
        )
        self.assertEqual(matched["id"], "ph")

    def test_partial_ocr_can_reuse_one_card_and_leave_other_party_for_create(self):
        # A partial OCR result must not block the second reviewed party.  The
        # caller PATCHes the matching card, then POSTs only the missing one.
        rows = [{"id": "ocr-plaintiff", "ssdw": filing.PARTY_ROLE_CODES["plaintiffs"], "dwmc": "示丆某", "zzhm": ""}]
        self.assertEqual(
            filing._match_official_party(rows, filing.PARTY_ROLE_CODES["plaintiffs"], "示丆某", "919999000000000002")["id"],
            "ocr-plaintiff",
        )
        self.assertIsNone(filing._match_official_party(rows, filing.PARTY_ROLE_CODES["defendants"], "乙", "990000199001010050"))

    def test_effective_parties_counts_visible_incomplete_duplicates(self):
        # Named incomplete cards are visible on the official page. The review
        # must report the problem instead of hiding it behind a 2/2 count.
        rows = [
            {"id": "0", "ssdw": "1501_030109-1", "dwmc": "虚构示例企业丏有限公司", "dsrlx": "1501_000011-2", "zzhm": "919999000000000007"},
            {"id": "1", "ssdw": "1501_030109-1", "dwmc": "虚构示例企业丏有限公司", "dsrlx": "1501_000011-3", "zzhm": ""},
            {"id": "2", "ssdw": "1501_030109-1", "dwmc": "虚构示例企业丏有限公司", "dsrlx": "1501_000011-3", "zzhm": ""},
            {"id": "3", "ssdw": "1501_030109-2", "xm": "示三某", "dsrlx": "1501_000011-1", "zjhm": "990000199001010180"},
            {"id": "4", "ssdw": "1501_030109-2", "xm": "示三某", "dsrlx": "1501_000011-1", "zjhm": ""},
        ]
        effective = filing._effective_official_parties(rows)
        self.assertEqual(len(effective), 5)
        self.assertEqual({filing._party_name(p) for p in effective}, {"虚构示例企业丏有限公司", "示三某"})

    def test_review_lists_duplicates_and_incomplete_cards_without_deleting(self):
        cards = [{"id": "first", "ssdw": filing.PARTY_ROLE_CODES["plaintiffs"],
                  "dwmc": "示例甲公司", "zzhm": "919999000000000002"}]
        cards.extend([{**cards[0], "id": "second", "dwzsd": "示例地址"}, {"id": "placeholder"}])
        self.assertEqual(len(filing._party_review_issues(cards)), 2)
        self.assertEqual(len(cards), 3)

    def test_party_assignment_reserves_ids_and_never_reuses_a_card(self):
        role = filing.PARTY_ROLE_CODES["defendants"]
        rows = [{"ssdw": role, "id": "empty"}, {"ssdw": role, "id": "known", "zjhm": "B", "xm": "甲"}]
        facts = {"party_details": {"defendants": [{"name": n, "document_number": d} for n, d in
                                                 (("甲", "A"), ("甲", "B"), ("乙", "C"))]}}
        plan = filing._party_write_plan(rows, facts)
        self.assertEqual(plan[("defendants", "甲", "B")]["id"], "known")
        self.assertEqual(plan[("defendants", "甲", "A")]["id"], "empty")
        self.assertNotIn(("defendants", "乙", "C"), plan)
        rows[1]["zjhm"] = "conflict"
        with self.assertRaises(filing.HTTPException):
            filing._party_write_plan(rows, facts)
        self.assertIsNone(filing._match_official_party(rows[1:], role, "甲", "B"))

    def test_same_name_is_not_evidence_of_compatible_lawyer_identity(self):
        left = {"name": "示例律师", "practice_number": "P1"}
        right = {"name": "示例律师", "practice_number": "P2", "document_number": "ID"}
        notes = []
        self.assertEqual(filing._agent_with_profile(left, right, notes), left)
        self.assertTrue(notes)
        self.assertEqual(len(filing._dedupe_agents([left, right])), 2)

    def test_represented_plaintiff_is_resolved_from_the_same_authorization(self):
        parties = [{"name": n, "document_number": d} for n, d in (("甲公司", "A"), ("乙公司", "B"))]
        agent = {"name": "张三", "document_number": "990000199001010020",
                 "practice_number": "P1", "law_firm": "示例律师事务所"}
        facts = {"party_details": {"plaintiffs": parties}, "representation_mode": "lawyer_agent", "agents": [agent]}
        rows = [{"ssdw": filing.PARTY_ROLE_CODES["plaintiffs"], "dwmc": p["name"],
                 "zzhm": p["document_number"], "id": "row" + str(i)} for i, p in enumerate(parties)]
        draft = {"id": "example", "fyid": "court"}
        with self.assertRaises(filing.HTTPException):
            filing._agent_write_plan(facts, rows, [], draft)
        filing._infer_represented_parties(facts, [{"category": "authority", "text": "委托人：乙公司\n受委托人：张三"}], {})
        payload = filing._agent_write_plan(facts, rows, [], draft)[0]
        self.assertEqual(payload["bdlrid"], "row1")
        self.assertFalse(filing._filing_agent_warnings(facts, [payload], rows))
        wrong = {**payload, "bdlrid": "row0"}
        self.assertTrue(filing._filing_agent_warnings(facts, [wrong], rows))
        with self.assertRaises(filing.HTTPException):
            filing._agent_write_plan(facts, rows, [wrong], draft)

        issues = []
        filing._infer_represented_parties(facts, [{"category": "authority", "text": "委托人：甲公司\n受委托人：张三"}], {}, issues)
        self.assertEqual(agent["represented_numbers"], ["B"])
        self.assertIn("甲公司", issues[0])

    def test_two_grantors_only_fill_unambiguous_lawyer_cards(self):
        plaintiffs = [{"name": n, "document_number": d} for n, d in (("甲公司", "A"), ("乙公司", "B"))]
        lawyer = {"name": "张三", "document_number": "ID1", "document_type": "居民身份证",
                  "law_firm": "示例律所", "practice_number": "LAW", "represented_numbers": ["A", "B"]}
        facts = {"party_details": {"plaintiffs": plaintiffs}, "representation_mode": "lawyer_agent", "agents": [lawyer]}
        parties = [{"ssdw": filing.PARTY_ROLE_CODES["plaintiffs"], "dwmc": p["name"],
                    "zzhm": p["document_number"], "id": p["document_number"]} for p in plaintiffs]
        draft = {"id": "example", "fyid": "court"}
        first = {"id": "one", "xm": "张三", "zyzh": "LAW", "bdlrId": "A"}
        other = {"id": "two", "xm": "张三", "zyzh": "LAW", "bdlrid": ""}
        # A known relationship leaves only B for the remaining unbound card.
        plan = filing._agent_write_plan(facts, parties, [other, first], draft)
        self.assertEqual([(p["id"], p["bdlrid"]) for p in plan], [("one", "A"), ("two", "B")])
        # A named card can be matched in either order, without choosing by position.
        plan = filing._agent_write_plan(facts, parties, [{**other, "bdlrMc": "乙公司"}], draft)
        self.assertNotIn("id", plan[0])
        self.assertEqual(plan[1]["id"], "two")
        for rows in ([other], [{**other, "bdlrMc": "丙公司"}], [first, {**other, "bdlrMc": "甲公司"}]):
            with self.assertRaises(HTTPException):
                filing._agent_write_plan(facts, parties, rows, draft)

    def test_amount_conversion_does_not_round_or_strip_malformed_grouping(self):
        for value, expected in (("人民币３.５０万元整", "35000"), ("￥ 1,008.00元", "1008"),
                                ("1，0，08", ""), ("3.00001万元", "30000.1"), ("1.234567万元", "12345.67"),
                                ("12,345.60元", "12345.6"), ("0.01", "0.01"), ("0.001", ""),
                                ("1.0000001万元", ""), ("1.00000000000000000000000000001万", ""),
                                ("3万元至5万元", ""), ("负20元", "")):
            self.assertEqual(filing._official_claim_amount(value), expected, value)

    def test_ambiguous_local_certificate_assignments_and_local_service_confirmation(self):
        facts = {"agents": [{"name": "张三"}, {"name": "李四"}]}
        unknown = {"category": "lawyer_certificate", "name": "执业证扫描件.pdf",
                   "path": "/example/unknown.pdf", "mtime_ns": 1, "size_bytes": 25, "selected": True, "readable": True}
        first = {**unknown, "name": "张三执业证.pdf", "assigned_agent": "李四"}
        with self.assertRaisesRegex(filing.HTTPException, "对应的代理人"):
            filing._validate_agent_certificates(facts, [first, unknown])
        assigned = unknown.copy()
        filing._retain_certificate_choice(assigned, unknown, {"assigned_agent": "李四"})
        filing._validate_agent_certificates(facts, [first, assigned])
        changed = {**unknown, "mtime_ns": 2}
        filing._retain_certificate_choice(changed, assigned, {})
        self.assertNotIn("assigned_agent", changed)
        with self.assertRaisesRegex(filing.HTTPException, "对应的代理人"):
            filing._validate_agent_certificates(facts, [first, {**assigned, "persistent": True, "agent_name": "其他律师"}])
        self.assertNotIn("送达地址", filing._missing_official_required_fields({}, [{"category": "service_address", "selected": True}]))
        self.assertIn("送达地址", filing._missing_official_required_fields({}, [{"generated_online": True, "selected": True}]))

    def test_civil_does_not_relabel_passports_or_other_countries(self):
        base = {"identity_type": "natural_person", "name": "示例甲", "gender": "女", "document_number": "A123456"}
        for changes in [{"document_type": "护照"}, {"nationality": "其他地区"},
                        {"identity_type": "legal_entity", "legal_representative": {"document_type": "护照", "document_number": "P1"}}]:
            with self.assertRaises(filing.HTTPException):
                filing._party_payload({**base, **changes}, "plaintiffs", {"id": "example", "fyid": "court"})

    def test_facts_reason_keeps_the_complete_pleading_body(self):
        source = "民事起诉状\n诉讼请求：请求判令付款。\n事实与理由：第一项事实。\n第二项理由。\n此致\n某人民法院"
        self.assertEqual(filing._extract_full_facts_reason(source), "第一项事实。\n第二项理由。")
        self.assertEqual(filing._extract_facts(source)["facts_reason"], "第一项事实。\n第二项理由。")

    def test_cause_uses_party_capacities_not_a_nearby_execution_label(self):
        source = """民事起诉状
原告（保全申请人）：示丆某
被告（案外人）：乙
诉讼请求：请求准许继续保全查封。
事实与理由：被告提出排除执行申请，现提起执行异议之诉。"""
        facts = filing._extract_facts(source)
        self.assertEqual(facts["cause"], "申请执行人执行异议之诉")
        self.assertEqual(facts["cause_decision"]["source"], "document_party_capacity")

    def test_cause_keeps_unknown_execution_subtype_open_for_review(self):
        source = """民事起诉状
原告：示丆某
被告：示一某
事实与理由：双方就执行异议之诉发生争议。"""
        self.assertEqual(filing._extract_facts(source)["cause"], "")

    def test_inferred_cause_still_requires_one_enabled_official_code(self):
        label = "申请执行人执行异议之诉"
        options = [{"name": label, "id": "disabled", "disabled": True}]
        with patch.object(filing, "automated_filing_api_call", new=AsyncMock(
                return_value={filing.CIVIL_CAUSE_TREE_GROUP: options})) as api:
            with self.assertRaises(HTTPException):
                asyncio.run(filing._official_civil_cause(label))
            options.append({"name": label, "id": "one"})
            self.assertEqual(asyncio.run(filing._official_civil_cause(label)), (label, "one"))
            options.append({"name": label, "id": "two"})
            with self.assertRaises(HTTPException):
                asyncio.run(filing._official_civil_cause(label))
            self.assertTrue(all(call.args[0] == "GET" for call in api.await_args_list))

    def test_verified_cause_candidates_are_data_driven(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE case_manager_court_online_layy(court_name TEXT,cause TEXT,cause_code TEXT,detail_json TEXT,updated_at TEXT,id INTEGER)")
        conn.execute("INSERT INTO case_manager_court_online_layy VALUES(?,?,?,?,?,?)", (
            "甲人民法院", "示例案由甲", "A-1", "{}", "2026-01-01", 1,
        ))
        conn.execute("INSERT INTO case_manager_court_online_layy VALUES(?,?,?,?,?,?)", (
            "乙人民法院", "示例案由乙", "B-2", "{}", "2026-01-02", 2,
        ))
        candidates = filing._verified_cause_candidates(conn, "甲人民法院")
        self.assertEqual(candidates[0]["label"], "示例案由甲")
        self.assertEqual(candidates[0]["code"], "A-1")

    def test_ai_sources_include_complaint_authority_and_party_identity_only(self):
        sources = filing._ai_source_materials([
            {"name": "起诉状.docx", "category": "complaint", "path": "/a", "readable": True, "size_bytes": 1},
            {"name": "委托书.pdf", "category": "authority", "path": "/b", "readable": True, "size_bytes": 1},
            {"name": "原告资料.pdf", "category": "identity", "path": "/c", "readable": True, "size_bytes": 1},
            {"name": "身份证.pdf", "category": "identity", "path": "/d", "readable": True, "size_bytes": 1},
            {"name": "证据册.pdf", "category": "evidence", "path": "/e", "readable": True, "size_bytes": 1},
        ])
        self.assertEqual([item["category"] for item in sources], ["complaint", "authority", "identity", "identity"])

    def test_party_payload_uses_confirmed_fields_and_verified_codes(self):
        payload = filing._party_payload({
            "name": "示丆某", "identity_type": "legal_entity", "document_number": "919999000000000002",
            "address": "甲地", "legal_representative": {"name": "示七某", "title": "经理", "document_number": "990000199001010020", "mobile": "13800000200"},
        }, "plaintiffs", {"id": "draft-1", "fyid": "court-1"})
        self.assertEqual(payload["ssdw"], "1501_030109-1")
        self.assertEqual(payload["dsrlx"], filing.LEGAL_ENTITY_CODE)
        self.assertEqual(payload["zzlx"], filing.UNIFIED_CREDIT_CODE)
        self.assertEqual(payload["layyid"], "draft-1")
        self.assertNotIn("unknown", payload.values())

    def test_civil_representative_contact_is_a_filing_default_only(self):
        party = {"name": "示例单位", "identity_type": "legal_entity", "document_number": "919999000000000002",
                 "legal_representative": {"name": "示例代表", "mobile": ""}}
        facts = {"representation_mode": "lawyer_agent",
                 "agents": [{"name": "代理甲", "mobile": "１３８ ００００-０００１"}, {"name": "代理乙", "mobile": "13800000002"}]}
        draft = {"id": "draft", "fyid": "court"}
        for role in ("plaintiffs", "defendants", "third_parties"):
            facts["party_details"] = {role: [party]}
            row = filing._party_payload(party, role, draft, facts=facts)
            self.assertEqual(row["fddbrsjhm"], "13800000001" if role == "plaintiffs" else "")
            self.assertFalse(party["legal_representative"]["mobile"])
            self.assertEqual(filing._filing_party_warnings(facts, [row]), [])
            row["fddbrsjhm"] = ""
            self.assertEqual(any("负责人电话" in message for message in filing._filing_party_warnings(facts, [row])), role == "plaintiffs")
            row["fddbrsjhm"] = "13800000003"
            self.assertEqual(filing._party_payload(party, role, draft, facts=facts, existing=row)["fddbrsjhm"], "13800000003")
        facts["representation_mode"] = "self"
        self.assertEqual(filing._party_payload(party, "plaintiffs", draft, facts=facts)["fddbrsjhm"], "")

    def test_keep_first_phone_per_contact(self):
        from backend.execution_court import execution_party_payload, EXECUTION_CASE_TYPE
        draft = {"id": "draft", "fyid": "court", "ajlx": EXECUTION_CASE_TYPE}
        party = {"name": "示例公司", "identity_type": "legal_entity", "document_number": "919999000000000002",
                 "mobile": "020-12345678、020-12345679", "legal_representative": {"mobile": "13800000001、13800000002"}}
        for row in (filing._party_payload(party, "defendants", draft),
                    execution_party_payload(party, "respondents", draft)):
            self.assertEqual(row["fddbrgddh"], "020-12345678")
            self.assertEqual(row["fddbrsjhm"], "13800000001")
        for separator in (" ", "，", ";", "；", "/", "、", "或", "", chr(10)):
            self.assertEqual(filing._first_phone("13800000001" + separator + "13800000002"), "13800000001")
        self.assertEqual(filing._first_phone("138 0000 0001 13800000002"), "138 0000 0001")
        self.assertEqual(filing._first_phone("020-12345678-123"), "020-12345678-123")
        self.assertEqual(filing._first_phone("138 0000 0001"), "138 0000 0001")
        facts = {"respondents": [party], "agents": [{"mobile": "13800000003 13800000004"}],
                 "service_contact": {"mobile": "13800000005/13800000006"}}
        filing._filing_phones(facts)
        self.assertEqual(facts["agents"][0]["mobile"], "13800000003")
        self.assertEqual(facts["service_contact"]["mobile"], "13800000005")
        self.assertEqual(party["legal_representative"]["mobile"], "13800000001")

    def test_company_contact_is_written_and_checked_separately(self):
        party = {"name": "示例公司", "identity_type": "legal_entity", "document_number": "919999000000000002",
                 "mobile": "02012345678"}
        facts = {"party_details": {"defendants": [party]}}
        row = filing._party_payload(party, "defendants", {"id": "draft", "fyid": "court"}, facts=facts)
        self.assertEqual(row["fddbrgddh"], party["mobile"])
        self.assertEqual(row["fddbrsjhm"], "")
        row["fddbrgddh"] = ""
        self.assertTrue(any("单位电话" in warning for warning in filing._filing_party_warnings(facts, [row])))

    def test_opponent_phone_reuse_is_limited_to_current_case(self):
        archived = {"mobile": "13800000001", "legal_representative": {"mobile": "13800000001", "name": "甲"}}
        self.assertEqual(filing._opponent_profile(archived), {"legal_representative": {"name": "甲"}})
        self.assertIn("mobile", archived["legal_representative"])
        facts = {"agents": [{"mobile": "13800000001"}], "party_details": {"third_parties": [
            {"name": "乙", "identity_type": "natural_person", "mobile": "１３８-００００ ０００１"}]}}
        with patch.object(filing, "_filing_phone_presets", return_value=[{"mobile":"13800000002"}]):
            for value in ("１３８-００００ ０００１", "13800000002", ""):
                facts["party_details"]["third_parties"][0]["mobile"] = value
                with self.assertRaisesRegex(HTTPException, "对方当事人电话"):
                    filing._require_opponent_phones(None, facts, False)
            facts["party_details"]["third_parties"][0]["mobile"] = "13800000003"
            filing._require_opponent_phones(None, facts, False)

    def test_civil_review_rejects_phone_in_representative_id(self):
        rep = dict(name="代表甲", document_type="居民身份证", document_number="138 0000 0001")
        party = dict(name="单位甲", identity_type="legal_entity", document_number="EXAMPLE",
                     legal_representative=rep)
        facts = dict(case_name="１", party_details=dict(third_parties=[party]))
        missing = filing._missing_official_required_fields(facts)
        self.assertIn("案件名称不能仅填数字", missing)
        self.assertTrue(any("第三人" in s and "手机号" in s for s in missing))
        with self.assertRaisesRegex(HTTPException, "手机号"):
            filing._party_payload(party,"third_parties",dict(id="1",fyid="demo"))
        rep["document_number"] = ""
        self.assertFalse(filing._civil_identity_issue(party))

    def test_party_payload_rejects_unreviewed_identity(self):
        with self.assertRaises(Exception) as blocked:
            filing._party_payload({"name": "示丆某", "identity_type": "unknown", "document_number": "x"}, "plaintiffs", {"id": "draft-1", "fyid": "court-1"})
        self.assertEqual(getattr(blocked.exception, "status_code", None), 422)

    def test_natural_party_derives_gender_and_supports_third_party(self):
        payload = filing._party_payload({
            "name": "甲", "identity_type": "natural_person", "document_number": "990000199001010050",
            "nationality": "中国", "mobile": "13800000200", "address": "甲地",
        }, "third_parties", {"id": "draft-1", "fyid": "court-1"})
        self.assertEqual(payload["ssdw"], "1501_030109-5")
        self.assertEqual(payload["cgj"], "中国")
        self.assertEqual(payload["cxb"], "男")

    def test_agent_payload_binds_lawyer_to_confirmed_plaintiff(self):
        payload = filing._agent_payload(
            {"name": "示丅某", "document_number": "990000199001010020", "practice_number": "14400000000000000", "law_firm": "示万某事务所", "mobile": "13800000200"},
            {"id": "party-1", "dwmc": "示丆某"},
            {"id": "draft-1", "fyid": "court-1"},
        )
        self.assertEqual(payload["bdlrid"], "party-1")
        self.assertEqual(payload["dlrlx"], "1501_000013-1")
        self.assertEqual(payload["cdlrlx"], "执业律师")

    def test_material_slot_maps_reviewed_categories_to_official_slots(self):
        slots = [{"id": "complaint", "clmc": "起诉状"}, {"id": "agent", "clmc": "委托代理人委托手续和身份材料"}]
        self.assertEqual(filing._material_slot({"category": "complaint"}, slots)["id"], "complaint")
        self.assertEqual(filing._material_slot({"category": "law_firm_letter"}, slots)["id"], "agent")

    def test_service_address_requires_an_attached_file_not_a_generation_flag(self):
        empty_slot = [{"id": "service", "clmc": "送达地址确认书", "wjs": []}]
        attached_slot = [{"id": "service", "clmc": "送达地址确认书", "wjs": [{"id": "file-1"}]}]
        self.assertFalse(filing._service_address_is_attached(empty_slot))
        self.assertTrue(filing._service_address_is_attached(attached_slot))

    def test_service_address_uses_only_the_lawyer_designated_signature(self):
        signatures = [
            {"version": "20260622113345", "qssj": "2026-06-22 11:33:45", "osspath": "new"},
            {"version": "20251027175751", "qssj": "2025-10-27 17:57:51", "osspath": "selected"},
        ]
        self.assertEqual(filing._service_address_signature(signatures)["osspath"], "selected")

    def test_schema_and_scan_routes_keep_the_latest_job(self):
        db_path = Path(self.temp.name) / "test.db"

        def get_db():
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            self.connections.append(conn)
            return conn

        class App:
            def __init__(self): self.routes = {}
            def get(self, path):
                def deco(fn): self.routes[("GET", path)] = fn; return fn
                return deco
            def post(self, path):
                def deco(fn): self.routes[("POST", path)] = fn; return fn
                return deco
            def delete(self, path):
                def deco(fn): self.routes[("DELETE", path)] = fn; return fn
                return deco

        async def fake_ai(model, messages):
            self.assertEqual(model, "opencode:deepseek-flash")
            self.assertTrue(messages)
            return json.dumps({
                "court_name": "佛山市南海区人民法院",
                "case_type": "民事一审",
                "cause": "买卖合同纠纷",
                "lawsuit_request": "请求判令被告支付货款。",
                "claim_amount": "100000元",
                "plaintiffs": [{"name": "示丆某", "identity_type": "legal_entity", "confidence": 0.96}],
                "defendants": [{"name": "示一某", "identity_type": "legal_entity", "confidence": 0.96}],
                "representation_mode": "lawyer_agent",
                "material_classifications": [{"name": "原告营业执照.pdf", "category": "identity", "confidence": 0.98, "reason": "营业执照"}],
                "field_confidence": {"court_name": 0.9}, "review_notes": ["请核对受诉法院。"],
            }, ensure_ascii=False)

        def fake_parse(path):
            return {"content": "此致 佛山市南海区人民法院。原告示丆某诉被告示一某买卖合同纠纷。"}

        class FakeRequest:
            def __init__(self, value): self.value = value
            async def json(self): return self.value

        app = App()
        filing.register_automated_filing_routes(app, get_db, parse_file=fake_parse, call_ai=fake_ai)
        self.assertIn(("POST", "/api/automated-filing/jobs/{job_id}/api-execute/ocr"), app.routes)
        with get_db() as conn:
            conn.execute("INSERT INTO automated_filing_jobs(folder_path,real_path,folder_name,status,created_at,updated_at) VALUES(?,?,?,'draft',?,?)",
                         (str(self.root), str(self.root.resolve()), self.root.name, "2026-01-01", "2026-01-01"))
            conn.commit()
        result = app.routes[("GET", "/api/automated-filing/jobs/latest")]()
        self.assertEqual(result["job"]["folder_name"], "网上立案")
        scanned = asyncio.run(app.routes[("POST", "/api/automated-filing/scan")](FakeRequest({"folder_path": str(self.root)})))
        enhanced = asyncio.run(app.routes[("POST", "/api/automated-filing/jobs/{job_id}/ai-extract")](scanned["id"]))
        self.assertEqual(enhanced["facts"]["court_name"], "佛山市南海区人民法院")
        self.assertEqual(enhanced["facts"]["plaintiffs"], ["示丆某"])
        self.assertEqual(enhanced["ai"]["field_confidence"]["court_name"], 0.9)
        with self.assertRaises(Exception) as blocked:
            asyncio.run(app.routes[("POST", "/api/automated-filing/jobs/{job_id}/confirm")](
                scanned["id"], FakeRequest({"facts": enhanced["facts"], "materials": enhanced["materials"]})
            ))
        self.assertEqual(getattr(blocked.exception, "status_code", None), 422)
        facts = dict(enhanced["facts"])
        facts.update({
            "case_name": "示丆某与示一某买卖合同纠纷",
            "party_details": {
                "plaintiffs": [{"name": "示丆某", "identity_type": "legal_entity", "document_number": "919999000000000002", "nationality": "中国", "address": "甲地"}],
                "defendants": [{"name": "示一某", "identity_type": "legal_entity", "document_number": "919999000000000003", "nationality": "中国", "address": "乙地"}],
                "third_parties": [],
            },
            "agents": [{"name": "示万某", "document_number": "990000199001010050", "practice_number": "14400000000000000", "law_firm": "示万某事务所"}],
            "agent": {"name": "示万某", "document_number": "990000199001010050", "practice_number": "14400000000000000", "law_firm": "示万某事务所"},
            "service_contact": {"mobile": "13800000200", "address": "甲地"},
        })
        confirmed = asyncio.run(app.routes[("POST", "/api/automated-filing/jobs/{job_id}/confirm")](
            scanned["id"], FakeRequest({"facts": facts, "materials": enhanced["materials"]})
        ))
        self.assertEqual(confirmed["status"], "confirmed")


class FilingCertificateRegressionTests(unittest.TestCase):
    def setUp(self):
        AutomatedFilingTests.setUp(self)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(lambda: [conn.close() for conn in self.connections])
        from fastapi import FastAPI
        self.db_path = Path(self.temp.name) / "certificate-test.db"
        def get_db():
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            self.connections.append(conn)
            return conn
        self.get_db = get_db
        app = FastAPI()
        filing.register_automated_filing_routes(app, get_db)
        self.routes = {route.path: route.endpoint for route in app.routes if hasattr(route, "endpoint") and "DELETE" not in route.methods}
        self.delete_route = next(route.endpoint for route in app.routes
                                 if route.path.endswith("/jobs/{job_id}") and "DELETE" in route.methods)
        # POST and GET share this path; retain the uploader explicitly.
        self.upload = next(route.endpoint for route in app.routes
                           if route.path == "/api/automated-filing/lawyer-certificates" and "POST" in route.methods)

    def upload_certificate(self):
        import os
        from io import BytesIO
        from unittest.mock import patch
        from fastapi import UploadFile
        with patch.dict(os.environ, {"LEGAL_KB_RUNTIME_DIR": self.temp.name}):
            result = asyncio.run(self.upload(agent_name="示例律师", file=UploadFile(filename="执业证.pdf", file=BytesIO(b"%PDF-1.7 example"))))
        self.assertEqual(Path(result["item"]["file_path"]).read_bytes(), b"%PDF-1.7 example")
        return result["item"]

    def create_job(self, materials, facts=None):
        with self.get_db() as conn:
            cursor = conn.execute("INSERT INTO automated_filing_jobs(folder_path,real_path,folder_name,status,facts_json,materials_json,created_at,updated_at) VALUES(?,?,?,'confirmed',?,?,?,?)",
                                  (str(self.root), str(self.root), self.root.name, json.dumps(facts or {}), json.dumps(materials), "2026-01-01", "2026-01-01"))
            conn.commit()
            return cursor.lastrowid

    def test_first_run_token_flow_finishes_with_no_synced_history(self):
        from unittest.mock import AsyncMock, patch

        # The simulated court updates rows synchronously. Keep every read and
        # yield to the event loop without charging network sleeps to the timeout.
        real_sleep = asyncio.sleep

        async def poll(delay):
            await real_sleep(0 if delay == 0.3 else delay)

        samples = (
            ("北京市海淀区人民法院", "申请执行人执行异议之诉"),
            ("哈尔滨市南岗区人民法院", "买卖合同纠纷"),
            ("杭州市西湖区人民法院", "建设工程施工合同纠纷"),
            ("郑州市金水区人民法院", "申请执行人执行异议之诉"),
            ("成都市武侯区人民法院", "买卖合同纠纷"),
            ("西安市雁塔区人民法院", "建设工程施工合同纠纷"),
            ("深圳市南山区人民法院", "申请执行人执行异议之诉"),
        )
        start = self.routes["/api/automated-filing/jobs/{job_id}/api-execute"]
        status = self.routes["/api/automated-filing/jobs/{job_id}/execution-status"]
        real_create_task = asyncio.create_task
        root = filing.FILING_API_PATH
        for index, (court_name, cause) in enumerate(samples, 1):
            with self.subTest(court=court_name, cause=cause):
                self.db_path = Path(self.temp.name) / f"first-filing-{index}.db"
                filing._ensure_schema(self.get_db)
                court_id, draft_id, cause_code = f"test-court-{index}", f"test-draft-{index}", f"test-cause-{index}"
                plaintiff = {"name": "示例甲公司", "identity_type": "legal_entity", "document_number": "919999000000000002", "nationality": "中国", "address": "示例地址"}
                defendant = {**plaintiff, "name": "示例乙公司", "document_number": "919999000000000003"}
                facts = {
                    "court_name": court_name, "cause": cause, "case_type": "民事一审",
                    "representation_mode": "lawyer_agent", "case_name": "示例民事纠纷",
                    "lawsuit_request": "请求履行合同", "claim_amount": "3000",
                    "party_details": {"plaintiffs": [plaintiff], "defendants": [defendant]},
                    "agents": [{"name": "示例律师", "document_number": "990000199001010050",
                                "practice_number": "14400000000000000", "law_firm": "示例律师事务所"}],
                }
                material_specs = [
                    ("complaint", "民事起诉状.pdf"),
                    ("evidence", "买卖合同及对账单.pdf"),
                    ("identity", "原告营业执照.pdf"),
                    ("authority", "授权委托书.pdf"),
                ]
                materials = [
                    {"category": category, "name": filename, "path": str(self.root / filename), "selected": True, "readable": True}
                    for category, filename in material_specs
                ]
                job_id = self.create_job(materials, facts)
                with self.get_db() as conn:
                    self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name='case_manager_court_online_layy'").fetchone())

                detail = {"layy": {"id": draft_id, "fyid": court_id}, "dsrs": [], "dlrs": [], "sscls": []}
                for category, _ in material_specs + [("service_address", "")]:
                    detail["sscls"].append({"id": category, "clmc": filing.MATERIAL_SLOT_NAMES[category],
                                            "cllx": f"type-{category}", "wjs": []})
                reads = {
                    f"{root}/pz/court/tree/all": [{"text": "全国", "children": [{"text": court_name, "value": court_id}]}],
                    f"{root}/pz/fyinfo/{court_id}": {"id": court_id, "fyMc": court_name, "sfId": f"test-province-{index}", "cs": "示例市"},
                    f"{root}/pz/fy/ajlx/{court_id}/sp": [{"value": filing.OFFICIAL_CAUSE_GROUP_CIVIL_FIRST_INSTANCE}],
                    "/yzw-zxfw-sxfw/api/v1/user/info": {"cId": "test-current-user", "cJs": "2", "cDsrlx": filing.NATURAL_PERSON_CODE},
                    "/yzw-zxfw-lafw/api/v1/ay/tree/batch": {"data": {"0300": [{"name": "民事案由", "children": [{"name": cause, "id": cause_code}]}]}},
                    f"{root}/layy": [],
                    f"{root}/layy/layyxq/{draft_id}/0": detail,
                }
                calls, tasks = [], []

                async def api(method, path, payload=None):
                    calls.append((method, path))
                    if method == "GET" and path == f"{root}/layy/ocr":
                        for role, party in (("plaintiffs", plaintiff), ("defendants", defendant)):
                            detail["dsrs"].append({**filing._party_payload(party, role, detail["layy"]), "id": role})
                        return {}
                    if method == "GET":
                        return reads[path]
                    if method == "POST" and path == f"{root}/layy":
                        self.assertEqual(payload["fyid"], court_id)
                        self.assertEqual(payload["sfid"], f"test-province-{index}")
                        self.assertEqual(payload["sqrsf"], "11800010-2")
                        self.assertEqual(payload["sqrlx"], "11800011-1")
                        self.assertNotIn("sqrid", payload)
                        return draft_id
                    if method == "PATCH" and path == f"{root}/layy":
                        self.assertEqual(payload["laayMz"], cause_code)
                        self.assertEqual(payload["laay"], cause)
                        detail["layy"].update(payload)
                        return {}
                    if method == "PATCH" and path == f"{root}/layy/dsr":
                        next(p for p in detail["dsrs"] if p["id"] == payload["id"]).update(payload)
                        return {}
                    if method == "POST" and path == f"{root}/layy/dlr":
                        detail["dlrs"].append({**payload, "id": "test-agent"})
                        return {}
                    if path == "/yzw-zxfw-yhfw/api/v1/grxx/yjsd/list":
                        return [{"bh": "test-address"}]
                    if path == "/yzw-zxfw-ajfw/api/v1/dzqm/dzqmList":
                        return {"records": [{"version": "synthetic", "osspath": "test-current-signature"}]}
                    if method == "POST" and path in {f"{root}/layy/ssclfj", f"{root}/layy/ssclfj/upload"}:
                        if path.endswith("/upload"):
                            self.assertEqual(payload["qmPath"], "test-current-signature")
                        next(slot for slot in detail["sscls"] if slot["id"] == payload["ssclid"])["wjs"].append(payload)
                        return {}
                    self.fail(f"Unexpected official operation {method} {path}")

                def capture_task(coroutine):
                    task = real_create_task(coroutine)
                    tasks.append(task)
                    return task

                async def run():
                    with self.get_db() as db:
                        revision = filing._execution_revision(db.execute("SELECT * FROM automated_filing_jobs WHERE id=?", (job_id,)).fetchone())
                    with self.assertRaisesRegex(HTTPException, "对方当事人电话"):
                        await start(job_id, revision)
                    self.assertFalse(tasks)
                    self.assertTrue((await start(job_id, revision, opponent_phones_confirmed=True))["started"])
                    await asyncio.wait_for(tasks[-1], timeout=5)

                with patch.object(filing, "automated_filing_api_call", side_effect=api), \
                        patch.object(filing, "_active_account_id", return_value="test-account"), \
                        patch.object(filing, "automated_filing_upload_file", new=AsyncMock(return_value="test-object")), \
                        patch.object(filing.httpx, "AsyncClient") as client, \
                        patch.object(filing.asyncio, "sleep", new=poll), \
                        patch.object(filing.asyncio, "create_task", side_effect=capture_task):
                    client.return_value.__aenter__.return_value.post = AsyncMock()
                    asyncio.run(run())

                result = status(job_id)
                self.assertEqual(result["phase"], "complete", result["steps"])
                self.assertEqual(result["completed_count"], 7)
                self.assertEqual(result["draft_id"], draft_id)
                self.assertEqual(calls.count(("POST", f"{root}/layy")), 1)
                self.assertEqual(calls.count(("GET", f"{root}/layy/ocr")), 1)
                self.assertEqual(calls.count(("PATCH", f"{root}/layy/dsr")), 2)
                self.assertNotIn(("POST", f"{root}/layy/dsr"), calls)
                last_edit = max(i for i, item in enumerate(calls) if item == ("PATCH", f"{root}/layy/dsr"))
                self.assertGreaterEqual(calls[last_edit + 1:].count(("GET", f"{root}/layy/layyxq/{draft_id}/0")), 4)
                self.assertEqual(calls.count(("GET", "/yzw-zxfw-lafw/api/v1/ay/tree/batch")), 1)

    def test_unknown_create_result_does_not_repost_or_bind_another_blank(self):
        from fastapi import HTTPException
        from unittest.mock import AsyncMock, patch

        name = "示例市示例区人民法院"
        case_type = filing.OFFICIAL_CAUSE_GROUP_CIVIL_FIRST_INSTANCE
        drafts = [{"id": "test-old-blank", "fyid": "example", "fymc": name, "ajlx": case_type, "zt": "11800007-100"}]
        writes = []

        async def api(method, path, payload=None):
            if method == "POST":
                writes.append(payload)
                raise HTTPException(status_code=504, detail="timeout")
            if path.endswith("/user/info"):
                return {"cId": "test-person", "cJs": "2", "cDsrlx": filing.NATURAL_PERSON_CODE}
            return list(drafts)

        job_id = self.create_job([], {"court_name": name, "cause": "买卖合同纠纷", "representation_mode": "self"})
        create = self.routes["/api/automated-filing/jobs/{job_id}/api-execute/create-draft"]
        with patch.object(filing, "automated_filing_api_call", side_effect=api), \
                patch.object(filing, "_active_account_id", return_value="test-account"), \
                patch.object(filing, "_official_filing_court", new=AsyncMock(return_value={"fyid": "example", "sfid": "region"})), \
                patch.object(filing, "_official_civil_cause", new=AsyncMock(return_value=("买卖合同纠纷", "test-cause"))):
            with self.assertRaises(HTTPException) as timed_out:
                asyncio.run(create(job_id))
            self.assertEqual(timed_out.exception.status_code, 504)
            with self.assertRaises(HTTPException) as unknown:
                asyncio.run(create(job_id))
            self.assertEqual(unknown.exception.status_code, 409)
            drafts.append({**drafts[0], "id": "test-new-blank"})
            with self.assertRaises(HTTPException) as ambiguous:
                asyncio.run(create(job_id))
            self.assertEqual(ambiguous.exception.status_code, 409)
            saved = self.routes["/api/automated-filing/jobs/{job_id}"](job_id)["facts"]
            self.assertNotIn("api_draft_id", saved)
            self.assertIn("api_draft_attempt", saved)
            self.assertEqual(len(writes), 1)
            with patch.object(filing, "_active_account_id", return_value="other-account"):
                with self.assertRaises(HTTPException) as wrong_account:
                    asyncio.run(create(job_id))
            self.assertEqual(wrong_account.exception.status_code, 409)

    def test_direct_draft_routes_reject_a_different_account_before_network_access(self):
        from fastapi import HTTPException
        from unittest.mock import AsyncMock, patch

        job_id = self.create_job([], {"api_draft_id": "test-draft", "api_account_id": "test-owner"})
        prefix = "/api/automated-filing/jobs/{job_id}"
        api = AsyncMock()
        with patch.object(filing, "automated_filing_api_call", api), \
                patch.object(filing, "_active_account_id", return_value="other-account"):
            for suffix in ("/official-check", "/api-execute/materials", "/api-execute/ocr",
                           "/api-execute/parties", "/api-execute/agent", "/api-execute/service-address"):
                with self.subTest(route=suffix), self.assertRaises(HTTPException) as failure:
                    asyncio.run(self.routes[prefix + suffix](job_id))
                self.assertEqual(failure.exception.status_code, 409)
        api.assert_not_awaited()

    def test_official_lookup_rejects_ambiguous_names(self):
        from fastapi import HTTPException
        from unittest.mock import AsyncMock, patch

        tree = [{"text": "示例区人民法院", "value": "a"}, {"text": "示例区人民法院", "value": "b"}]
        cause_tree = {"data": {"0300": [{"name": "示例纠纷", "id": "a"}, {"name": "示例纠纷", "id": "b"}]}}
        api = AsyncMock(side_effect=[tree, cause_tree])
        with patch.object(filing, "automated_filing_api_call", api):
            with self.assertRaisesRegex(HTTPException, "匹配到多家法院"):
                asyncio.run(filing._official_filing_court("示例区人民法院"))
            with self.assertRaisesRegex(HTTPException, "存在同名选项"):
                asyncio.run(filing._official_civil_cause("示例纠纷"))

    def test_ocr_fast_path_patches_proven_cards_without_creating_duplicates(self):
        from unittest.mock import AsyncMock, patch
        party = {"name": "示例街道菉塘村集体经济组织", "identity_type": "legal_entity",
                 "document_number": "919999000000000002", "address": "示例街道菉塘村85号",
                 "legal_representative": {"name": "示例代表"}}
        facts = {"api_draft_id": "draft", "party_details": {
            "third_parties": [party], "defendants": [{"name": "示例乙", "identity_type": "natural_person",
                                                         "document_number": "990000199001010050", "gender": "男"}]}}
        job_id = self.create_job([], facts)
        rows = []
        calls = []
        async def api(method, path, payload=None):
            calls.append((method, path))
            if method == "PATCH":
                next(row for row in rows if row["id"] == payload["id"]).update(payload)
                return {}
            if path.endswith("/ocr"):
                rows.extend([{"id": "org", "ssdw": filing.PARTY_ROLE_CODES["third_parties"],
                              "dwmc": "示例街道塘村集体经济组织", "dwzsd": "示例街道塘村85号", "fddbrxm": "示例代表"},
                             {"id": "person", "ssdw": filing.PARTY_ROLE_CODES["defendants"], "xm": "示例乙"}])
                return {}
            self.assertEqual(method, "GET")
            return {"layy": {"id": "draft", "fyid": "court"}, "dsrs": rows}
        with patch.object(filing, "automated_filing_api_call", side_effect=api), \
                patch.object(filing.asyncio, "sleep", new=AsyncMock()):
            ocr = self.routes["/api/automated-filing/jobs/{job_id}/api-execute/ocr"]
            parties = self.routes["/api/automated-filing/jobs/{job_id}/api-execute/parties"]
            result = asyncio.run(ocr(job_id))
            self.assertTrue(result["facts"]["api_ocr_proven_variant"])
            asyncio.run(parties(job_id))
            asyncio.run(parties(job_id))  # Retry after all names have been corrected.
        self.assertFalse(any(method == "POST" for method, _ in calls))
        self.assertEqual(len([1 for _, path in calls if path.endswith("/ocr")]), 1)
        self.assertEqual(rows[0]["dwmc"], party["name"])
        self.assertEqual(len([1 for method, _ in calls if method == "PATCH"]), 4)
        with self.get_db() as conn:
            event = conn.execute("SELECT detail_json FROM automated_filing_events WHERE job_id=? AND stage='api_ocr'", (job_id,)).fetchone()
            detail = json.loads(event[0])
            self.assertTrue(detail["proven_variant"])
            self.assertIn("poll_seconds", detail)

    def test_changed_fast_path_rows_stop_before_any_write(self):
        from unittest.mock import AsyncMock, patch
        from fastapi import HTTPException
        facts = {"api_draft_id": "draft", "api_ocr_state": "recognized", "api_ocr_proven_variant": True,
                 "party_details": {"third_parties": [{"name": "示例街道菉塘村集体经济组织",
                  "identity_type": "legal_entity", "address": "示例街道菉塘村85号",
                  "legal_representative": {"name": "示例代表"}}]}}
        job_id = self.create_job([], facts)
        api = AsyncMock(return_value={"layy": {"id": "draft"}, "dsrs": []})
        with patch.object(filing, "automated_filing_api_call", api), patch.object(filing.asyncio, "sleep", new=AsyncMock()):
            with self.assertRaises(HTTPException):
                asyncio.run(self.routes["/api/automated-filing/jobs/{job_id}/api-execute/parties"](job_id))
        self.assertTrue(all(call.args[0] == "GET" for call in api.await_args_list))

    def test_upload_and_reclassify_keep_certificate_and_selection(self):
        item = self.upload_certificate()
        _, materials, _, _ = filing._scan_folder(str(self.root))
        job_id = self.create_job(materials)
        get = self.routes["/api/automated-filing/jobs/{job_id}"]
        result = get(job_id)
        certificate = next(m for m in result["materials"] if m.get("persistent"))
        self.assertEqual(certificate["path"], item["file_path"])
        self.assertFalse(certificate["selected"], "New files require review before official upload")
        certificate["selected"] = True
        with self.get_db() as conn:
            conn.execute("UPDATE automated_filing_jobs SET materials_json=? WHERE id=?", (json.dumps(result["materials"]), job_id))
            conn.commit()
        refreshed = asyncio.run(self.routes["/api/automated-filing/jobs/{job_id}/reclassify-materials"](job_id))
        self.assertTrue(next(m for m in refreshed["materials"] if m.get("persistent"))["selected"])
        self.assertEqual(len([m for m in refreshed["materials"] if m.get("persistent")]), 1)

    def test_selected_library_certificate_uploads_to_agent_slot_idempotently(self):
        from unittest.mock import AsyncMock, patch
        item = self.upload_certificate()
        material = {"path": item["file_path"], "name": item["file_name"], "category": "lawyer_certificate",
                    "persistent": True, "selected": True, "readable": True}
        job_id = self.create_job([material], {"api_draft_id": "test-draft"})
        slot = {"id": "agent-slot", "clmc": "委托代理人委托手续和身份材料", "cllx": "agent-type", "wjs": []}
        async def api(method, path, payload=None):
            if method == "GET":
                return {"layy": {"id": "test-draft", "fyid": "test-court"}, "sscls": [slot]}
            self.assertEqual(payload["ssclid"], "agent-slot")
            slot["wjs"].append(payload)
            return {}
        upload = AsyncMock(return_value="test-object")
        with patch.object(filing, "automated_filing_api_call", side_effect=api), patch.object(filing, "automated_filing_upload_file", upload), patch.object(filing.httpx, "AsyncClient") as client:
            client.return_value.__aenter__.return_value.post = AsyncMock()
            execute = self.routes["/api/automated-filing/jobs/{job_id}/api-execute/materials"]
            asyncio.run(execute(job_id))
            asyncio.run(execute(job_id))
        self.assertEqual(upload.await_count, 1)
        self.assertEqual(len(slot["wjs"]), 1)

    def test_same_named_materials_survive_interrupted_registration_and_require_matching_versions(self):
        materials = []
        for subfolder in ("示例甲", "示例乙"):
            path = self.root / subfolder / "合同.pdf"
            path.parent.mkdir()
            path.write_bytes(subfolder.encode())
            materials.append({"category": "evidence", "name": path.name, "path": str(path), "selected": True,
                              "relative_path": str(path.relative_to(self.root)), "readable": True,
                              "size_bytes": path.stat().st_size, "mtime_ns": path.stat().st_mtime_ns})
        job_id = self.create_job(materials, {"api_draft_id": "example-draft"})
        slot = {"id": "evidence-slot", "clmc": filing.MATERIAL_SLOT_NAMES["evidence"], "wjs": []}
        visible = False

        async def api(method, path, payload=None):
            if method == "GET":
                current = slot if visible else {**slot, "wjs": []}
                return {"layy": {"id": "example-draft", "fyid": "example-court"}, "sscls": [current]}
            self.assertEqual(method, "POST")
            slot["wjs"].append({**payload, "id": "file-" + str(len(slot["wjs"]))})
            raise asyncio.TimeoutError("registration accepted, response lost")

        upload = AsyncMock(side_effect=["object-a", "object-b"])
        route = self.routes["/api/automated-filing/jobs/{job_id}/api-execute/materials"]
        with patch.object(filing, "automated_filing_api_call", side_effect=api), \
                patch.object(filing, "automated_filing_upload_file", upload), \
                patch.object(filing.httpx, "AsyncClient") as client:
            client.return_value.__aenter__.return_value.post = AsyncMock()
            with patch.object(filing.asyncio, "sleep", return_value=None), \
                    self.assertRaisesRegex(HTTPException, "未重复上传"):
                asyncio.run(route(job_id))
            visible = True
            first = slot["wjs"].pop()
            with self.assertRaisesRegex(HTTPException, "尚未确认上次登记结果"):
                asyncio.run(route(job_id))
            self.assertEqual(upload.await_count, 1)
            slot["wjs"].append(first)
            saved = asyncio.run(route(job_id))
            self.assertEqual(len({item["wjmc"] for item in slot["wjs"]}), 2)
            self.assertEqual(filing._civil_attachment_warnings(saved, [slot]), [])
            self.assertFalse(any(item.get("pending") for item in saved["facts"]["api_material_records"]))
            asyncio.run(route(job_id))
            first["id"] = "replaced-elsewhere"
            self.assertIn(materials[0]["relative_path"], "\n".join(filing._civil_attachment_warnings(saved, [slot])))
            with self.assertRaisesRegex(HTTPException, "同名材料"):
                asyncio.run(route(job_id))
            first["id"] = "file-0"
            Path(materials[1]["path"]).write_bytes(b"replaced")
            self.assertIn(materials[1]["relative_path"], "\n".join(filing._civil_attachment_warnings(saved, [slot])))
            with self.assertRaisesRegex(HTTPException, "材料发生变化"):
                asyncio.run(route(job_id))
            self.assertEqual(upload.await_count, 2)

    def test_resume_after_five_steps_updates_single_precreated_unbound_lawyer(self):
        from unittest.mock import patch

        plaintiff = {"name": "示例甲公司", "document_number": "DEMO-P"}
        agent = {"name": "张三", "document_type": "居民身份证", "document_number": "DEMO-L",
                 "practice_number": "LAW-1", "law_firm": "演示律师事务所", "mobile": "13800000000"}
        facts = {"representation_mode": "lawyer_agent", "party_details": {"plaintiffs": [plaintiff]},
                 "agents": [agent], "api_draft_id": "demo-draft"}
        job_id = self.create_job([{"category": "service_address_online", "generated_online": True, "selected": False}], facts)
        base = "/api/automated-filing/jobs/{job_id}/"
        status = self.routes[base + "execution-status"]
        steps = status(job_id)["steps"]
        with self.get_db() as conn:
            for step in steps[:5]:
                filing._event(conn, job_id, step["id"], "已完成")
            filing._event(conn, job_id, "api_agent", "代理关系不明确", status="failed")
            conn.execute("UPDATE automated_filing_jobs SET status='api_failed' WHERE id=?", (job_id,))
            conn.commit()
        parties = [{"ssdw": filing.PARTY_ROLE_CODES["defendants"], "id": "defendant", "zjhm": "DEMO-D"},
                   {"ssdw": filing.PARTY_ROLE_CODES["plaintiffs"], "id": "plaintiff", "dwmc": "示例甲公司", "zzhm": "DEMO-P"},
                   {"ssdw": filing.PARTY_ROLE_CODES["third_parties"], "id": "third", "zzhm": "DEMO-T"}]
        seeded = {"xm": "张三", "zjhm": "DEMO-L", "zyzh": "LAW-1", "bdlrid": "", "id": "account-card", "sfsqr": "1",
                  "gj": "1501_GB0006-156", "cgj": "中国"}
        layy = {"id": "demo-draft", "fyid": "demo-court"}
        writes = []

        async def portal(method, path, payload=None):
            if method == "GET" and "/layyxq/" in path:
                return {"layyxq": {"layy": layy, "dsrs": parties, "dlrs": [seeded], "sscls": []}}
            writes.append((method, path.rsplit("/", 1)[-1]))
            self.assertEqual(writes, [("PATCH", "dlr")])
            self.assertEqual((payload["id"], payload["bdlrid"], payload["sfsqr"]), ("account-card", "plaintiff", "1"))
            self.assertTrue(payload["noDelete"])
            self.assertEqual((payload["gj"], payload["cgj"]), ("1501_GB0006-156", "中国"))
            seeded.update(payload)
            return {}

        async def scenario():
            self.assertEqual(status(job_id)["completed_count"], 5)
            result = await self.routes[base + "api-execute"](job_id, expected_revision=status(job_id)["revision"])
            self.assertTrue(result["started"])
            for _ in range(30):
                await asyncio.sleep(0)
                if not status(job_id)["is_running"]:
                    break
            self.assertEqual(status(job_id)["completed_count"], 7, status(job_id)["steps"])
            self.assertEqual(writes, [("PATCH", "dlr")])
            self.assertEqual(status(job_id)["steps"][5]["detail"]["updated"], 1)
            self.assertFalse(filing._filing_agent_warnings(facts, [seeded], parties))

        with patch.object(filing, "automated_filing_api_call", side_effect=portal), patch.object(filing, "_active_account_id", return_value="anonymous"):
            asyncio.run(scenario())
        for row in ({**seeded, "bdlrid": "", "bdlrMc": "其他委托人"},
                    {**seeded, "bdlrid": "defendant"}, {**seeded, "bdlrid": "", "zyzh": "OTHER"},
                    {**seeded, "bdlrid": "", "xm": "李四"}, {**seeded, "bdlrid": "", "id": ""}):
            with self.assertRaises(filing.HTTPException):
                filing._agent_write_plan(facts, parties, [row], layy)
        unbound = {**seeded, "bdlrid": ""}
        with self.assertRaisesRegex(filing.HTTPException, "暂未返回证件信息"):
            filing._agent_write_plan(facts, parties, [{"xm": agent["name"], "id": "name-only"}], layy)
        with self.assertRaises(filing.HTTPException):
            filing._agent_write_plan(facts, parties, [unbound, {**unbound, "id": "duplicate"}], layy)
        self.assertTrue(filing._filing_agent_warnings(facts, [unbound], parties))

    def test_recover_agent_response_and_resume_without_creating_duplicate_cards(self):
        from unittest.mock import patch

        route = self.routes["/api/automated-filing/jobs/{job_id}/api-execute/agent"]
        person = {"name": "示例原告", "document_number": "ORG-1"}
        lawyer = {"name": "张三", "document_type": "居民身份证", "document_number": "ID-1",
                  "practice_number": "LAW-1", "law_firm": "示例律师事务所", "mobile": "13800000000"}
        facts = {"representation_mode": "lawyer_agent", "party_details": {"plaintiffs": [person]},
                 "agents": [lawyer], "api_draft_id": "demo"}
        job_id = self.create_job([], facts)
        parties = [{"ssdw": filing.PARTY_ROLE_CODES["plaintiffs"], "id": "p", "xm": "示例原告", "zjhm": "ORG-1"}]
        writes, cards = [], []
        hidden, stale, partial = True, 0, 0

        async def api(method, path, payload=None):
            nonlocal stale, partial
            if method == "GET":
                rows = [] if hidden else [dict(card) for card in cards]
                visible_parties = parties
                if partial and rows:
                    # The court sends parties and the account card in separate updates.
                    if partial == 3:
                        visible_parties = []
                    elif partial == 2:
                        rows[0] = {"xm": rows[0]["xm"], "id": rows[0]["id"]}
                    else:
                        rows[0].pop("id")
                    partial -= 1
                if stale and rows:
                    rows[0]["bdlrid"] = ""
                    stale -= 1
                return {"layy": {"id": "demo", "fyid": "court"}, "dsrs": visible_parties, "dlrs": rows}
            self.assertTrue(path.endswith("/layy/dlr"))
            writes.append(method)
            if method == "POST":
                self.assertFalse(cards, "unknown POST must never be replayed")
                cards.append({**payload, "id": "row", "bdlrid": ""})
                raise asyncio.TimeoutError("已创建但未收到响应")
            self.assertEqual(payload["id"], "row")
            cards[0].update(payload)
            stale = 1
            raise filing.HTTPException(504, "已保存但未收到响应")

        with patch.object(filing, "automated_filing_api_call", side_effect=api), \
                patch.object(filing, "_active_account_id", return_value="anonymous"), \
                patch.object(filing.asyncio, "sleep", return_value=None):
            for _ in range(2):
                with self.assertRaisesRegex(filing.HTTPException, "未重复新增"):
                    asyncio.run(route(job_id))
            self.assertEqual(writes, ["POST"])
            hidden, partial = False, 3
            result = asyncio.run(route(job_id))
            self.assertEqual(partial, 0)
            self.assertEqual(cards[0]["bdlrid"], "p")
            self.assertFalse(result["facts"].get("api_pending_agent"))
            cards[0]["bdlrId"] = cards[0].pop("bdlrid")
            asyncio.run(route(job_id))
            self.assertEqual(writes, ["POST", "PATCH"])

    def test_newly_visible_account_card_recovers_without_second_post_or_login_replay(self):
        from unittest.mock import patch

        route = self.routes["/api/automated-filing/jobs/{job_id}/api-execute/agent"]
        person = {"name": "示例原告", "document_number": "ORG-1"}
        lawyer = {"name": "张三", "document_type": "居民身份证", "document_number": "ID-1",
                  "practice_number": "LAW-1", "law_firm": "示例律师事务所", "mobile": "13800000000"}
        facts = {"representation_mode": "lawyer_agent", "party_details": {"plaintiffs": [person]},
                 "agents": [lawyer], "api_draft_id": "demo"}
        job_id = self.create_job([], facts)
        parties = [{"ssdw": filing.PARTY_ROLE_CODES["plaintiffs"], "id": "p", "xm": "示例原告", "zjhm": "ORG-1"}]
        writes, cards = [], []

        async def api(method, path, payload=None):
            if method == "GET":
                return {"layy": {"id": "demo", "fyid": "court"}, "dsrs": parties, "dlrs": cards}
            writes.append(method)
            if len(writes) == 1:
                raise HTTPException(401, "登录失效")
            if method == "POST":
                cards.append({"id": "account", "xm": "张三", "zjhm": "ID-1", "sfsqr": "1"})
                raise HTTPException(422, "代理人已存在")
            self.assertEqual((payload["id"], payload["bdlrid"]), ("account", "p"))
            cards[0].update(payload)
            return {}

        with patch.object(filing, "automated_filing_api_call", side_effect=api), \
                patch.object(filing, "_active_account_id", return_value="anonymous"), \
                patch.object(filing.asyncio, "sleep", return_value=None):
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(route(job_id))
            self.assertEqual(caught.exception.status_code, 401)
            self.assertEqual(writes, ["POST"])
            # A separate user-initiated attempt sees an account card created mid-request.
            result = asyncio.run(route(job_id))
            self.assertEqual(writes, ["POST", "POST", "PATCH"])
            self.assertEqual(len(cards), 1)
            self.assertFalse(result["facts"].get("api_pending_agent"))
            self.assertEqual(cards[0]["sfsqr"], "1")

    def test_agent_repair_does_not_upload_evidence_or_downgrade_a_completed_draft(self):
        selected = [{"name": name, "path": str(self.root / name), "category": category,
                     "readable": True, "selected": True}
                    for name, category in [("授权委托书.pdf", "authority"), ("买卖合同及对账单.pdf", "evidence")]]
        job_id = self.create_job(selected, {"api_draft_id": "example-draft", "representation_mode": "lawyer_agent"})
        with self.get_db() as conn:
            conn.execute("UPDATE automated_filing_jobs SET status='api_service_address_generated' WHERE id=?", (job_id,))
            filing._event(conn, job_id, "api_materials", "原材料已上传")
            filing._invalidate_civil_steps(conn, job_id, {"api_materials"}, agent_only=True)
            conn.commit()
        slot = {"id": "agent-slot", "clmc": filing.MATERIAL_SLOT_NAMES["authority"], "wjs": []}

        async def api(method, path, payload=None):
            if method == "GET":
                return {"layy": {"id": "example-draft", "fyid": "example-court"}, "sscls": [slot]}
            slot["wjs"].append(payload)
            return {}

        route = self.routes["/api/automated-filing/jobs/{job_id}/api-execute/materials"]
        with patch.object(filing, "automated_filing_api_call", side_effect=api), \
                patch.object(filing, "automated_filing_upload_file", new=AsyncMock(return_value="object")) as upload, \
                patch.object(filing.httpx, "AsyncClient") as client:
            client.return_value.__aenter__.return_value.post = AsyncMock()
            result = asyncio.run(route(job_id, agent_only=True))
        self.assertEqual(result["status"], "api_service_address_generated")
        self.assertEqual(upload.await_count, 1)
        self.assertEqual(upload.await_args.args[0].name, "授权委托书.pdf")
        self.assertEqual(result["events"][0]["stage"], "api_materials")
        self.assertEqual(result["events"][0]["status"], "done")

    def test_service_opt_out_and_review_never_write_or_request_a_signature(self):
        job_id = self.create_job([{"category": "service_address_online", "generated_online": True,
                                   "readable": True, "selected": False, "path": "generated:address"}],
                                 {"api_draft_id": "example-draft"})
        detail = {"layy": {"id": "example-draft"}, "dsrs": [
            {"id": "blank", "ssdw": filing.PARTY_ROLE_CODES["plaintiffs"]},
            {"id": "one", "ssdw": filing.PARTY_ROLE_CODES["plaintiffs"], "mc": "示例单位", "zzhm": "EXAMPLE"},
            {"id": "two", "ssdw": filing.PARTY_ROLE_CODES["plaintiffs"], "mc": "示例单位", "zzhm": "EXAMPLE"},
        ], "sscls": [{"id": "service", "clmc": filing.MATERIAL_SLOT_NAMES["service_address"], "wjs": []}]}
        api = AsyncMock(return_value=detail)
        with patch.object(filing, "automated_filing_api_call", api):
            result = asyncio.run(self.routes["/api/automated-filing/jobs/{job_id}/api-execute/service-address"](job_id))
            self.assertTrue(result["events"][0]["detail"]["skipped"])
            checked = asyncio.run(self.routes["/api/automated-filing/jobs/{job_id}/official-check"](job_id))
        self.assertEqual(api.await_count, 2)
        for call in api.await_args_list:
            self.assertEqual(call.args[0], "GET")
            self.assertIn("layyxq/example-draft", call.args[1])
        self.assertEqual(checked["removed_placeholder_cards"], 0)
        self.assertEqual(checked["removed_exact_duplicate_cards"], 0)
        self.assertTrue(checked["field_warnings"])
        self.assertEqual(checked["revision"], result["revision"])

    def test_postal_address_comparison_only_reads_current_account_addresses(self):
        job_id = self.create_job([], {"api_account_id": "owner"})
        route = self.routes["/api/automated-filing/jobs/{job_id}/postal-addresses"]
        record = {"bh": "id", "dzMc": "示例省示例市示例区", "xxdz": "示例市示例区示例路8号A座16楼", "sjhm": "13800000001"}
        api = AsyncMock(return_value={"data": {"records": [record]}})
        with patch.object(filing, "automated_filing_api_call", api):
            with patch.object(filing, "_active_account_id", return_value="other"):
                with self.assertRaises(HTTPException) as error:
                    asyncio.run(route(job_id))
                self.assertEqual(error.exception.status_code, 409)
                api.assert_not_awaited()
            with patch.object(filing, "_active_account_id", return_value="owner"):
                self.assertEqual(asyncio.run(route(job_id)), {"addresses": ["示例省示例市示例区示例路8号A座16楼"]})
        api.assert_awaited_once_with("POST", "/yzw-zxfw-yhfw/api/v1/grxx/yjsd/list", {"pageNum": 1, "pageSize": 1000})

    def test_direct_basic_info_writer_excludes_delete_and_parallel_write(self):
        facts = {"api_draft_id": "example-draft", "cause": "买卖合同纠纷", "api_cause_for": "买卖合同纠纷",
                 "api_cause_code": "test", "api_cause_label": "买卖合同纠纷", "claim_amount": "1.234567万元"}
        job_id = self.create_job([], facts)
        route = self.routes["/api/automated-filing/jobs/{job_id}/api-execute/basic-info"]

        async def scenario():
            started, release = asyncio.Event(), asyncio.Event()

            async def api(method, path, payload=None):
                if method == "PATCH":
                    self.assertEqual(payload["sqbdje"], "12345.67")
                    started.set()
                    await release.wait()
                return {"layy": {"id": "example-draft", "laayMz": "test", "sqbdje": 12345.67}}

            with patch.object(filing, "automated_filing_api_call", side_effect=api):
                write = asyncio.create_task(route(job_id))
                await asyncio.wait_for(started.wait(), timeout=2)
                with self.assertRaises(HTTPException) as exc:
                    self.delete_route(job_id)
                self.assertEqual(exc.exception.status_code, 409)
                with self.assertRaises(HTTPException) as exc:
                    await route(job_id)
                self.assertEqual(exc.exception.status_code, 409)
                release.set()
                self.assertEqual((await write)["status"], "api_basic_info_written")
        asyncio.run(scenario())

    def test_lawyer_mode_requires_an_agent_and_known_mode(self):
        missing = filing._missing_official_required_fields({"representation_mode": "lawyer_agent", "agents": []})
        self.assertIn("律师代理人资料", missing)
        missing = filing._missing_official_required_fields({"representation_mode": "unknown", "agents": [{"name": "示例律师"}]})
        self.assertIn("代理身份/权限（已填写代理人，请选择）", missing)

    def test_confirmation_blocks_missing_authority(self):
        from fastapi import HTTPException
        _, materials, _, _ = filing._scan_folder(str(self.root))
        materials = [m for m in materials if m["category"] != "authority"]
        job_id = self.create_job(materials)
        class Request:
            async def json(self):
                return {"facts": {"representation_mode": "lawyer_agent"}, "materials": materials}
        with self.assertRaises(HTTPException) as raised:
            asyncio.run(self.routes["/api/automated-filing/jobs/{job_id}/confirm"](job_id, Request()))
        self.assertIn("授权委托书", raised.exception.detail)


if __name__ == "__main__":
    unittest.main()
