"""Property scoping, source matching and translations for the provider panels."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import types
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1] / "custom_components/utility_bills"
package = types.ModuleType("_provider_ui_test")
package.__path__ = [str(ROOT)]
sys.modules[package.__name__] = package
from _provider_ui_test.provider_ui import enrich_list


class TestProviderUI(TestCase):
    def setUp(self):
        supply = dict(provider="edison", active=True, utility="gas", contract_id="12345678901234")
        water = dict(provider="aqp", active=True, utility="water", contract_id="123456")
        self.db = dict(
            supplies=dict(e=supply, a=water),
            sources=dict(
                e=dict(kind="portal", provider="edison", selected=[dict(
                    utility="gas", point=supply["contract_id"])]),
                a=dict(kind="myaqp", active=True),
            ),
            invoices=dict(
                review=dict(supply_id="e", status="review", property_id="A", document="private"),
                other=dict(supply_id="e", status="review", property_id="B"),
                shared=dict(supply_id="e", status="review", archived=True,
                            property_id="B", shared_costs={"A": {}}),
                paid=dict(supply_id="a", status="approved", allocations={"A": {}}, document="private"),
                unrelated=dict(status="review"),
            ),
        )
        self.result = dict(sources=[dict(id="e"), dict(id="a")],
                           supplies=[dict(id="e", provider="edison"), dict(id="a", provider="aqp")],
                           items=[])

    def test_release_versions_match(self):
        manifest = json.loads((ROOT / "manifest.json").read_text())
        self.assertEqual(manifest["domain"], "utility_bills")
        version = manifest["version"]
        self.assertRegex(version, r"^\d+\.\d+\.\d+(?:rc\d+)?$")
        frontend = (ROOT / "frontend/utility-bills-card.js").read_text()
        self.assertIn(f"utility-cards.js?v={version}'", frontend)
        for doc in ("README.md", "docs/setup-it.md", "CHANGELOG.md"):
            self.assertIn(f"/utility_bills_static/utility-bills-card.js?v={version}`",
                          (ROOT.parents[1] / doc).read_text())

    def test_scoped_counts_ignore_ledger_pagination(self):
        old = deepcopy(self.db)
        enrich_list(self.db, self.result, "A")
        edison, water = self.result["supplies"]
        self.assertEqual(edison["bills"], dict(total=2, review=1, pdf=1))
        self.assertEqual(water["bills"], dict(total=1, review=0, pdf=1))
        self.assertEqual(self.result["sources"][0]["supply_ids"], ["e"])
        self.assertNotIn("provider", self.result["sources"][1])
        self.assertNotIn("123456", json.dumps(self.result))
        self.assertNotIn("private", json.dumps(self.result))
        self.assertEqual(self.db, old)

    def test_disconnected_or_unmatched_supply(self):
        self.db["supplies"]["e"]["active"] = False
        enrich_list(self.db, self.result, "")
        self.assertEqual(self.result["sources"][0]["supply_ids"], [])
        self.assertEqual(self.result["supplies"][0]["bills"]["review"], 2)

    def test_aqp_portal_uses_local_supply_ids(self):
        self.db["sources"]["a"] = dict(kind="portal", provider="aqp", selected=["a"])
        enrich_list(self.db, self.result, "B")
        self.assertEqual(self.result["sources"][1]["supply_ids"], ["a"])
        self.assertEqual(self.result["supplies"][1]["bills"]["total"], 0)

    def test_menu_steps_and_translations(self):
        for file in ("strings.json", "translations/it.json", "translations/en.json"):
            options = json.loads((ROOT / file).read_text())["options"]
            steps = options["step"]
            for parent in ("init", "edison_manage", "aqp_home", "connection_actions", "connections"):
                for key in steps[parent]["menu_options"]:
                    self.assertTrue(steps[key]["title"])
            for step in ("aqp_add", "aqp_details"):
                self.assertNotIn("utility", steps[step]["data"])
                self.assertNotIn("provider", steps[step]["data"])
            for step in ("edison_settings", "edison_manage", "edison_disconnect"):
                self.assertNotIn("token", steps[step].get("data", {}))
