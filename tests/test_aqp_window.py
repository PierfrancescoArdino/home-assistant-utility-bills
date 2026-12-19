"""The rolling MyAQP window is based on verified issue dates, not IDs."""
from datetime import date
from pathlib import Path
import sys
import types
from unittest import TestCase

package = types.ModuleType("_aqp_window_test")
package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/utility_bills")]
sys.modules[package.__name__] = package
from _aqp_window_test.aqp_schema import BillingSchema, verified_issue_dates
from _aqp_window_test.aqp_native import last_year, known_invoice_dates


class Window(TestCase):
    def test_calendar_year(self):
        self.assertEqual(last_year(date(2026, 12, 19)), date(2025, 12, 19))
        self.assertEqual(last_year(date(2024, 2, 29)), date(2023, 2, 28))

    def test_filter_before_download(self):
        schema = BillingSchema(["account"], {}, issued_since=date(2025, 12, 19),
                               known_issued={"123456": {"1": date(2026, 2, 1),
                                                        "2": date(2026, 6, 1)}})
        schema.current = "123456"
        rows = [
            {"XBLNR": "0001", "BLDAT": "20260201", "FAEDN": "20260301"},
            {"XBLNR": "0002", "BLDAT": "20260601", "FAEDN": "20260701"},
            {"XBLNR": "0003", "BLDAT": "20241219", "FAEDN": "20250119"},
            {"XBLNR": "0004", "BLDAT": "20251219", "FAEDN": "20260119"},
            {"XBLNR": "0005", "BLDAT": "00000000", "FAEDN": "20250119"},
        ]
        bills, _ = schema.page({"response": [{"T_EC_ITEMS": rows}]})
        self.assertEqual([b.number for b in bills], ["0001", "0002", "0004", "0005"])
        self.assertEqual(schema.history_stats, {"history_rows": 5, "before_cutoff": 1,
                                                "unknown_issue_dates": 1})
        self.assertNotIn(("123456", "0003"), schema.listed)

    def test_ambiguous_dates_do_not_drop_unverified_invoice(self):
        known = {"1": date(2026, 2, 1), "2": date(2026, 6, 1)}
        rows = [
            ({"BLDAT": "20260201", "BUDAT": "20260201"}, "1"),
            ({"BLDAT": "20260601", "BUDAT": "20260601"}, "2"),
            ({"BLDAT": "20241201", "BUDAT": "20261201"}, "3"),
        ]
        self.assertNotIn("3", verified_issue_dates(rows, known))
        self.assertNotIn("3", verified_issue_dates(rows, {}))

    def test_conflicting_or_unconfirmed_ledger_dates_are_not_anchors(self):
        base = dict(provider="aqp", utility="water", contract_id="123456",
                    document="original.pdf", number="001", issued="2026-02-01")
        rows = [("a", base), ("b", dict(base, issued="2026-02-02")),
                ("c", dict(base, number="002", document=None)),
                ("d", dict(base, number="003"))]
        self.assertEqual(known_invoice_dates(rows), {"123456": {"3": date(2026, 2, 1)}})
