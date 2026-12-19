"""Consumption extraction and navigation regression checks."""
import ast
import importlib.util
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1] / "custom_components/utility_bills"
spec = importlib.util.spec_from_file_location("cover", ROOT / "consumption.py")
cover = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cover)


class TestCover(TestCase):
    def test_edison(self):
        row = dict(provider="edison", utility="electricity", period_start="2026-02-01", period_end="2026-03-31")
        page = "3 Consumo fatturato    Offerta\n 1.203,50 kWh di cui\nEffettivi 01/02/2026 - 31/03/2026 1.203,50 kWh\nTOTALI 1.203,50 kWh"
        self.assertEqual(cover.usage(page, row), dict(consumption="1203.50", consumption_unit="kWh"))
        self.assertFalse(cover.usage(page.replace("TOTALI 1.203,50", "TOTALI 97"), row))
        self.assertFalse(cover.usage(page + "\n" + page, row))
        self.assertFalse(cover.usage(page, dict(row, period_start="2026-02-02")))

    def test_water(self):
        row = dict(provider="aqp", utility="water", period_start="2026-02-01", period_end="2026-03-31")
        page = ("Il consumo dal 01.02.26 al 31.03.26 è di 26 metri cubi\n"
                "Consumo medio annuo 120 mc\nConsumi stimati già fatturati 10 mc\nlettura stimata")
        self.assertEqual(cover.usage(page, row), dict(consumption="26", consumption_unit="m³",
                                                      usage_adjustment=True, usage_estimated=True))
        self.assertFalse(cover.usage(page.replace("01.02.26", "02.02.26"), row))
        self.assertFalse(cover.usage("Consumo medio annuo 120 mc", row))

    def test_every_static_step_has_handler(self):
        module = ast.parse((ROOT / "config_flow.py").read_text())
        cls = next(x for x in module.body if isinstance(x, ast.ClassDef) and x.name == "BillsOptionsFlow")
        handlers = {x.name for x in cls.body if isinstance(x, ast.AsyncFunctionDef)}
        for node in ast.walk(cls):
            if isinstance(node, ast.keyword) and node.arg == "step_id" and isinstance(node.value, ast.Constant):
                self.assertIn("async_step_" + node.value.value, handlers)
