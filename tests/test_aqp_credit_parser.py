"""Regression tests for the two verified AQP carried-forward payment layouts."""
from pathlib import Path
import sys
import types
from unittest import TestCase, IsolatedAsyncioTestCase

package = types.ModuleType("_aqp_credit_parser_test")
package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/utility_bills")]
sys.modules[package.__name__] = package
from _aqp_credit_parser_test.parsers import aqp, ParseError


HEADER = """Acquedotto Pugliese
Fattura n. 00123000000001
Del 12/09/2023   Scadenza 13/10/2023
Contratto 3000000001
Periodo dal 02/03/2023 al 30/08/2023 - Conguaglio
"""


class CarriedForward(TestCase):
    def test_credit_remains_negative(self):
        record = aqp("", HEADER + """Totale fattura € -25,50
IMPORTO A CREDITO € -25,50
Tale importo a Suo credito Le sarà detratto dal totale della
prossima fattura.
""")
        self.assertEqual(record["amount_cents"], -2550)
        self.assertEqual(record["due_cents"], -2550)
        self.assertEqual(record["due"], "2023-10-13")
        self.assertTrue(record["payment_deferred"])

    def test_credit_with_adjacent_column_text(self):
        record = aqp("", HEADER + """Totale fattura € -25,50
IMPORTO A CREDITO € -25,50
Tale importo a Suo credito Le sarà detratto dal totale della     Testo colonna destra
prossima fattura.
""")
        self.assertEqual(record["amount_cents"], -2550)
        self.assertTrue(record["payment_deferred"])

    def test_small_amount_deferred(self):
        record = aqp("", HEADER + """Totale fattura € 1,20
IMPORTO DA PAGARE € 1,20
Tale importo Le sarà addebitato sulla prossima fattura.
Verifichi la presenza dell'eventuale bollettino a saldo dei debiti pregressi.
""")
        self.assertEqual(record["amount_cents"], 120)
        self.assertEqual(record["due_cents"], 120)
        self.assertTrue(record["payment_deferred"])

    def test_normal_payment_keeps_due_date_cross_check(self):
        record = aqp("", HEADER + """Totale fattura € 25,50
IMPORTO DA PAGARE € 25,50
entro il 13/10/2023
""")
        self.assertNotIn("payment_deferred", record)
        for tail in ("entro il 14/10/2023", "", "Tale importo verrà gestito"):
            with self.assertRaises(ParseError):
                aqp("", HEADER + "Totale fattura € 25,50\nIMPORTO DA PAGARE € 25,50\n" + tail)

    def test_unconfirmed_credit_is_rejected(self):
        for text in (
            "Totale fattura € -25,50\nIMPORTO A CREDITO € -25,50",
            "Totale fattura € 25,50\nIMPORTO A CREDITO € 25,50\n"
            "Tale importo a Suo credito Le sarà detratto dal totale della prossima fattura.",
        ):
            with self.assertRaises(ParseError):
                aqp("", HEADER + text)


class Diagnostics(TestCase):
    def test_only_fixed_codes_are_public(self):
        from _aqp_credit_parser_test.aqp_native import sync_failure
        self.assertEqual(sync_failure(ParseError("Missing or incomplete MyAQP PDF"), {}),
                         "pdf_missing_or_incomplete")
        self.assertEqual(sync_failure(ParseError("private response"), {"pdf_attempts": 2, "pdf_ok": 1}),
                         "pdf_invalid_or_unavailable")
        self.assertEqual(sync_failure(TimeoutError("private"), {}), "scan_timeout")
        self.assertEqual(sync_failure(RuntimeError("private"), {}), "portal_invalid_or_storage")


class MissingOriginal(IsolatedAsyncioTestCase):
    async def test_missing_original_does_not_hide_later_invoice(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch
        from _aqp_credit_parser_test import portals
        rows = [portals.RemoteBill("123456", "water", str(i), str(i)) for i in range(2)]
        async def bills():
            for row in rows:
                yield row
        pdf = b"%PDF-1.4"
        error = portals.DocumentContentUnavailable("Missing or incomplete MyAQP PDF")
        client = SimpleNamespace(provider="aqp", bills=bills,
                                 download=AsyncMock(side_effect=[error, pdf]))
        stats, results = {}, []
        with patch.object(portals, "validate_document", return_value={"provider": "aqp"}):
            with self.assertRaises(portals.DocumentContentUnavailable):
                async for item in portals.pull(client, set(), isolate_invalid=True, stats=stats):
                    results.append(item)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0][0], portals.bill_uid("aqp", rows[1]))
        self.assertEqual(stats["pdf_missing"], 1)
        self.assertEqual(stats["pdf_ok"], 1)
        self.assertEqual(stats["pdf_attempts"], 2)
