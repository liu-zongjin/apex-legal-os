"""Public-editor write contracts, exercised with anonymous temporary SQLite data."""
import unittest

from tests import test_series_manager as fixtures


class SeriesPublicEditingTests(unittest.TestCase):
    setUp = fixtures.SeriesManagerTests.setUp
    tearDown = fixtures.SeriesManagerTests.tearDown
    create_series = fixtures.SeriesManagerTests.create_series

    def edit(self, series, **changes):
        return self.client.patch(f"/api/case-manager/series/{series['id']}/public", json={
            "changes": {key: {"expected": before, "value": after} for key, (before, after) in changes.items()},
        })

    def read(self, series):
        return self.client.get(f"/api/case-manager/series/{series['id']}").json()

    def test_stale_field_conflicts_without_overwriting_unrelated_current_values(self):
        series = self.create_series()
        profile = series["profile"]
        first = self.edit(series, common_facts=(profile["common_facts"], "匿名更新案情"))
        second = self.edit(series, common_contract_terms=(profile["common_contract_terms"], "匿名更新条款"))
        self.assertEqual(first.json(), {"values": {"common_facts": "匿名更新案情"}})
        self.assertEqual(second.status_code, 200, second.text)
        conflict = self.edit(series, title=(series["title"], "不应保存的新名称"),
                             common_facts=(profile["common_facts"], "陈旧的修改"))
        self.assertEqual(conflict.status_code, 409)
        actual = self.read(series)
        self.assertEqual(actual["title"], series["title"])
        self.assertEqual(actual["profile"]["common_facts"], "匿名更新案情")
        self.assertEqual(actual["profile"]["common_contract_terms"], "匿名更新条款")

    def test_party_edit_keeps_ids_directory_links_and_inferred_subcase_parties_separate(self):
        series = self.create_series()
        path = f"/api/case-manager/series/{series['id']}"
        created = self.edit(series, parties=([], [
            {"party_group": "client", "role": "申请人", "name": "匿名共同主体甲", "credit_code": "001"},
            {"party_group": "other", "role": "第三人", "name": "匿名共同主体乙", "credit_code": "002"},
        ]))
        self.assertEqual(created.status_code, 200, created.text)
        parties = created.json()["values"]["parties"]
        expected = [{key: row[key] for key in ("id", "party_group", "role", "name", "credit_code")} for row in parties]
        updated = self.edit(series, parties=(expected, [{**expected[0], "role": "共同申请人"}, expected[1]]))
        self.assertEqual(updated.status_code, 200, updated.text)
        after = updated.json()["values"]["parties"]
        self.assertEqual(after[0]["id"], parties[0]["id"])
        self.assertEqual(after[0]["client_id"], parties[0]["client_id"])
        self.assertEqual(after[1], parties[1])

        empty_series = self.client.post("/api/case-manager/series", json={
            "title": "另一个匿名系列",
            "children": [{"display_name": "匿名子案", "parties": [{"party_group": "other", "name": "仅子案当事人"}]}],
        }).json()
        self.assertEqual(self.edit(empty_series, common_facts=("", "独立保存案情")).status_code, 200)
        self.assertEqual(self.read(empty_series)["parties"], [])
        self.assertEqual(self.client.get(path + "?view=public").json()["parties"][1]["role"], "第三人")

    def test_common_claim_number_can_change_without_losing_child_override(self):
        series = self.create_series()
        claim = self.claim_values(series)
        child = self.link_override(series)
        changed = self.edit(series, common_claims=([claim], [{**claim, "claim_code": "R999"}]))
        self.assertEqual(changed.status_code, 200, changed.text)
        payload = changed.json()
        self.assertEqual(payload["values"]["common_claims"][0]["id"], claim["id"])
        self.assertEqual(payload["values"]["common_claims"][0]["claim_code"], "R999")
        self.assertEqual(payload["stats"]["structured_claim_totals"], {"CNY": "250.10"})
        current = self.client.get(self.child_path(series)).json()
        self.assertEqual(current["claims"][0]["id"], child["claims"][0]["id"])
        self.assertEqual(current["claim_totals"], {"CNY": "150"})

    def test_common_claim_deletion_requires_matching_override_preview(self):
        series = self.create_series()
        child = self.link_override(series)
        path = f"/api/case-manager/series/{series['id']}/public"
        changes = {"common_claims": {"expected": [self.claim_values(series)], "value": []}}
        self.assertEqual(self.client.patch(path, json={"changes": changes}).status_code, 409)
        preview = self.client.patch(path, json={"changes": changes, "preview_claim_removals": True})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["claim_removals"][0]["override_id"], child["claims"][0]["id"])
        self.assertEqual(len(self.client.get(self.child_path(series)).json()["claims"]), 1)
        removed = self.client.patch(path, json={
            "changes": changes, "acknowledged_override_ids": [child["claims"][0]["id"]],
        })
        self.assertEqual(removed.status_code, 200, removed.text)
        self.assertEqual(removed.json()["values"]["common_claims"], [])
        self.assertEqual(self.client.get(self.child_path(series)).json()["claims"], [])

    def test_custom_fields_edit_independently_and_keep_table_configuration(self):
        series = self.create_series()
        a = {"key": "a", "label": "匿名字段甲", "value": "甲"}
        b = {"key": "b", "label": "匿名字段乙", "value": "乙"}
        self.assertEqual(self.edit(series, **{"custom:a": (None, a), "custom:b": (None, b)}).status_code, 200)
        revised = {**a, "value": "甲改"}
        self.assertEqual(self.edit(series, **{"custom:a": (a, revised), "custom:b": (b, None)}).status_code, 200)
        actual = self.read(series)["profile"]
        self.assertEqual(actual["custom_fields"], [revised])
        self.assertEqual(actual["table_columns"], series["profile"]["table_columns"])
        self.assertEqual(actual["table_settings"], series["profile"]["table_settings"])

    def test_custom_field_rename_preserves_order_and_rejects_stale_settings_atomically(self):
        series = self.create_series()
        field = "custom:notes:1"
        original = {"key": "notes:1", "label": "资料汇总", "value": "1"}
        order = ["title", field, "common_facts"]
        settings = [{"key": field, "label": "匿名通知 " * 20 + "https://example.invalid/doc", "hidden": False}]
        created = self.edit(series, **{field: (None, original)}, public_field_order=([], order),
                            public_field_settings=([], settings))
        self.assertEqual(created.status_code, 200, created.text)
        updated = {**original, "value": "第一行\n第二行"}
        renamed = [{**settings[0], "label": "资料链接"}]
        result = self.edit(series, **{field: (original, updated)}, public_field_settings=(settings, renamed))
        self.assertEqual(result.json()["values"], {field: updated, "public_field_settings": renamed})
        stale = self.edit(series, **{field: (updated, original)}, public_field_settings=(settings, []))
        self.assertEqual(stale.status_code, 409)
        profile = self.read(series)["profile"]
        self.assertEqual(profile["custom_fields"], [updated])
        self.assertEqual(profile["public_field_settings"], renamed)
        self.assertEqual(profile["public_field_order"], order)
        self.assertEqual(self.edit(series, **{"custom:": (None, original)}).status_code, 400)

    def test_contact_and_memo_fields_update_the_existing_shared_source(self):
        series = self.create_series()
        response = self.edit(series, court_contact=("", "匿名机构联系人"), party_contact=("", "匿名当事人联系人"),
                             series_memo=("", "匿名系列备忘"))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["values"], {
            "court_contact": "匿名机构联系人", "party_contact": "匿名当事人联系人", "series_memo": "匿名系列备忘",
        })
        actual = self.read(series)
        self.assertEqual(actual["court_contact"], "匿名机构联系人")
        self.assertEqual(actual["party_contact"], "匿名当事人联系人")
        self.assertEqual(actual["memo"], "匿名系列备忘")
        self.assertEqual(actual["profile"]["series_memo"], actual["memo"])
        self.assertEqual(actual["common_claims"], series["common_claims"])

    def child_path(self, series):
        return f"/api/case-manager/series/{series['id']}/children/{series['children'][0]['id']}"

    def link_override(self, series):
        linked = self.client.put(self.child_path(series), json={"claims": [{
            "parent_claim_id": series["common_claims"][0]["id"], "claim_mode": "replace",
            "claim_text": "匿名替换请求", "amount_text": "150", "currency": "CNY",
        }]})
        self.assertEqual(linked.status_code, 200, linked.text)
        return linked.json()

    def claim_values(self, series):
        fields = ("id", "claim_code", "claim_text", "amount_text", "currency", "calculation_basis", "legal_basis", "notes")
        return {key: series["common_claims"][0][key] for key in fields}
