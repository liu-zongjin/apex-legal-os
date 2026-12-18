import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts import apex_guard


ROOT = Path(__file__).resolve().parent.parent
REGISTRY = ROOT / "docs" / "architecture" / "shared-capabilities.json"


class SharedCapabilityRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = json.loads(REGISTRY.read_text(encoding="utf-8"))

    def test_capability_ids_are_unique(self):
        ids = [item["id"] for item in self.payload["capabilities"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_explicit_paths_exist(self):
        for item in self.payload["capabilities"]:
            for key in ("source", "consumers", "tests"):
                for value in item[key]:
                    if "*" not in value:
                        self.assertTrue((ROOT / value).exists(), f"{item['id']}: {value}")

    def test_shared_capabilities_document_compatibility(self):
        for item in self.payload["capabilities"]:
            self.assertTrue(item.get("compatibility"), item["id"])


class RuleLookupTests(unittest.TestCase):
    def test_business_term_symbol_and_regression_find_the_same_rule(self):
        for term in ("阶段留空", "stage_selection_explicit", r".\backend\case_manager.py",
                     "blank_does_not_inherit_a_historical_number", "8fdf88f0"):
            with self.subTest(term=term), redirect_stdout(StringIO()) as output:
                apex_guard.rules_report([term, "case-material-intake"])
                result = output.getvalue()
                self.assertIn("case-stage-empty", result)
                self.assertIn("#stage_selection_explicit", result)
                self.assertIn("test_case_stage_catalog.py::CaseStageCatalogTests::", result)
                self.assertNotIn("intake-current-cause", result)
        with redirect_stdout(StringIO()) as unrelated:
            apex_guard.rules_report(["stage_selection_explicit", "attachment-preview"])
        self.assertNotIn("case-stage-empty", unrelated.getvalue())

    def test_impact_scopes_rules_to_direct_code_and_test_paths(self):
        with redirect_stdout(StringIO()) as summary:
            apex_guard.impact_report(["frontend/case-manager/case-detail-fields.js"])
        self.assertIn("case-stage-empty", summary.getvalue())
        self.assertNotIn("intake-case-numbers", summary.getvalue())
        self.assertNotIn("::CaseStageCatalogTests", summary.getvalue())
        with redirect_stdout(StringIO()) as details:
            apex_guard.impact_report(["tests/test_case_stage_catalog.py"], details=True)
        self.assertIn("#stage_selection_explicit", details.getvalue())
        self.assertIn("::CaseStageCatalogTests::", details.getvalue())

    def test_registry_rejects_duplicate_ids_and_stale_links(self):
        item = next(row for row in apex_guard.load_registry()["capabilities"]
                    if row["id"] == "case-material-intake")
        rule = next(row for row in item["rules"] if row["id"] == "case-stage-empty")
        target = rule["tests"][0]
        for change in ({"when": " "}, {"tests": []}, {"tests": [target, target]},
                       {"tests": [target.replace("CaseStageCatalogTests", "WrongClass")]},
                       {"tests": [target + "_renamed"]},
                       {"anchors": ["backend/case_manager.py#stage_selection"]},
                       {"anchors": ["backend/ask_combined.py#citation_warnings"]}):
            broken = dict(item, rules=[dict(rule, **change)])
            with self.subTest(change=change), patch.object(apex_guard, "load_registry",
                    return_value={"schema_version": 1, "capabilities": [broken]}):
                with self.assertRaisesRegex(apex_guard.GuardFailure, "case-stage-empty"):
                    apex_guard.registry_check()
        duplicate = dict(item, id="another-capability", rules=[rule])
        with patch.object(apex_guard, "load_registry", return_value={
                "schema_version": 1, "capabilities": [item, duplicate]}):
            with self.assertRaisesRegex(apex_guard.GuardFailure, "case-stage-empty"):
                apex_guard.registry_check()


if __name__ == "__main__":
    unittest.main()

