import json
import shlex
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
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
    def test_old_python_stops_before_updating_api_snapshot(self):
        with patch.object(apex_guard.sys, "version_info", (3, 11)), \
                patch.object(apex_guard.sys, "argv", ["apex_guard.py", "api-update"]), \
                patch.object(apex_guard, "api_snapshot") as snapshot, redirect_stderr(StringIO()) as error:
            self.assertEqual(apex_guard.main(), 2)
        snapshot.assert_not_called()
        self.assertIn("3.12", error.getvalue())
        self.assertIn(".venv", error.getvalue())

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

    def test_qualified_impact_keeps_other_rules_in_the_same_file_out(self):
        for path in (r".\backend\case_workflows.py#save_plan",
                     "tests/test_case_workflows.py::WorkflowTests::test_fact_and_plan_export_rechecks_originals_before_publication"):
            with self.subTest(path=path), redirect_stdout(StringIO()) as output:
                apex_guard.impact_report([path])
                self.assertIn("review-original-recheck", output.getvalue())
                self.assertNotIn("fact-evidence-scope", output.getvalue())
        with redirect_stdout(StringIO()) as output, self.assertRaises(apex_guard.GuardFailure):
            apex_guard.impact_report(["backend/case_workflows.py#save_pla"], tests_only=True)
        self.assertEqual(output.getvalue(), "")

    def test_test_command_combines_linked_nodes_once_and_preserves_quoted_arguments(self):
        shared = "tests/with space/test_case.py::Checks::test_shared"
        other = "tests/it's $special/test_case.py::Checks::test_extra"
        rules = [dict(id="one", anchors=["example.py#first"], tests=[shared]),
                 dict(id="two", anchors=["example.py#second"], tests=[shared, other])]
        for rule in rules:
            rule.update(when="示例", requirement="检查", pitfall="反例")
        item = dict(id="example", source=["example.py"], consumers=[], rules=rules)
        with patch.object(apex_guard, "load_registry", return_value={"capabilities": [item]}):
            for report, terms in ((apex_guard.rules_report, ["示例"]),
                                  (apex_guard.impact_report, ["example.py#first", "example.py#second"])):
                with self.subTest(terms=terms), redirect_stdout(StringIO()) as output:
                    report(terms, tests_only=True)
                    self.assertEqual(shlex.split(output.getvalue()), ["python3", "-m", "pytest", "-q", "--", shared, other])
            with redirect_stdout(StringIO()), self.assertRaises(apex_guard.GuardFailure):
                apex_guard.rules_report(["无匹配"], tests_only=True)

    def test_registry_checks_code_and_field_anchors_without_using_comments_or_prose(self):
        with TemporaryDirectory() as tmp, patch.object(apex_guard, "ROOT", Path(tmp)):
            sources = ["example.py", "example.js"]
            (Path(tmp) / sources[0]).write_text(
                '"""removed_function"""\n# stale_name\nMAX_SIZE = 2\n'
                'async def outer(data):\n    def nested(): return data.get("field")\n'
                '    return {"value": nested(), "alias": data["key"]}\n'
                'removed_function()\n', encoding="utf-8")
            (Path(tmp) / sources[1]).write_text(
                'const url = "https://example.invalid"; const active = {flag: true, "quoted": 1};\n'
                "const escape = value => value.replace(/[&<>\"']/g, '');\n"
                'async function afterPattern() { return true; }\n'
                '// stale_name\n/* old_field: true */ const note = "old_field";', encoding="utf-8")
            (Path(tmp) / "test_case.py").write_text("def test_case(): pass\n", encoding="utf-8")
            anchors = ["example.py#" + name for name in ("outer", "nested", "MAX_SIZE", "field", "key", "value")]
            anchors += ["example.js#" + name for name in ("active", "flag", "quoted", "afterPattern")]
            rule = dict(id="example", anchors=anchors, when="示例", requirement="检查", pitfall="反例",
                        tests=["test_case.py::test_case"])
            item = dict(id="example", source=sources, consumers=[], tests=["test_case.py"], rules=[rule])
            with patch.object(apex_guard, "load_registry", return_value={"schema_version": 1, "capabilities": [item]}):
                with redirect_stdout(StringIO()):
                    apex_guard.registry_check()
                for anchor in ("example.py#removed_function", "example.py#stale_name",
                               "example.js#old_field", "example.js#stale_name"):
                    rule["anchors"] = [anchor]
                    with self.subTest(anchor=anchor), self.assertRaisesRegex(apex_guard.GuardFailure, "找不到登记的源码标识"):
                        apex_guard.registry_check()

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

