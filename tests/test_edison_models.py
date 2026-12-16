import json
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

spec = spec_from_file_location("edison_models", Path(__file__).resolve().parents[1] / "tools/edison_models.py")
models = module_from_spec(spec)
sys.modules[spec.name] = models
spec.loader.exec_module(models)


def test_contract_observations():
    rows = [
        {"codiceContratto": "private-1", "pod": "private-pod", "pdr": None, "stato": "A"},
        {"codiceContratto": "private-2", "pod": None, "pdr": "private-pdr", "stato": "B"},
    ]
    result = models.extract_contracts({"contracts": [
        {"contratti": rows}, {"contratti": rows}, {"unrelated": rows}
    ]})
    assert result.summary() == {
        "contract_lists": 2, "contract_rows": 4, "unique_valid_contracts": 2,
        "commodities": {"electricity": 1, "gas": 1},
        "repeated_rows": 2, "invalid_rows": 0, "conflicting_contracts": 0,
    }
    assert "private" not in json.dumps(result.summary())


def test_missing_invalid_and_conflicting_rows():
    row = {"codiceContratto": "one", "pod": "a", "pdr": None, "stato": "A"}
    result = models.extract_contracts({"contracts": [
        {"contratti": [row, {"pod": "a"}, {"codiceContratto": "two", "pod": 123}]},
        {"contratti": [{**row, "stato": "B"}, row]},
    ]})
    assert result.invalid == 2
    assert result.conflicts == 1
    assert result.contracts == []


def test_unknown_commodity_not_guessed():
    result = models.extract_contracts({"contracts": [{"contratti": [
        {"codiceContratto": "one", "pod": None, "pdr": None},
        {"codiceContratto": "two", "pod": "a", "pdr": "b"},
    ]}]})
    assert result.summary()["commodities"] == {"unknown": 1, "mixed": 1}


def test_invoice_observations_and_formats():
    row = {"numeroBolletta": "PRIVATE-ID", "importoTotale": "123,45",
           "consumo": "1.234,56", "dataEmissione": "01/12/2026",
           "dataScadenza": "2026-12-30", "dataPagamento": "",
           "statoBolletta": "PRIVATE-STATUS"}
    result = models.extract_invoices({"bills": [
        {"bollette": [row, {"importoTotale": "1"}]},
        {"bollette": [row]}, {"esito": {"stato": 200}},
    ]})
    summary = result.summary()
    assert summary["invoice_lists"] == 2
    assert summary["invoice_rows"] == 3
    assert summary["valid_invoice_observations"] == 2
    assert summary["invalid_rows"] == 1
    assert summary["observations_with_contract_code"] == 0
    assert summary["formats"]["amount"] == {"comma_separator": 2}
    assert summary["formats"]["consumption"] == {"grouped_dot_comma": 2}
    assert summary["formats"]["issued"] == {"slash_date": 2}
    assert summary["formats"]["due"] == {"iso_date": 2}
    assert summary["formats"]["paid"] == {"missing": 2}
    assert "PRIVATE" not in json.dumps(summary)
    assert "123,45" not in json.dumps(summary)
    assert models.number_format("12.34") == "dot_separator"
    assert models.number_format("12 kWh") == "number_with_known_unit"
    assert models.number_format("€ 12") == "currency_prefix"


def test_invoice_format_and_supply_diagnostics():
    result = models.extract_invoices({
        "contracts": [{"contratti": [
            {"codiceContratto": "private-code", "pod": "private-pod", "pdr": None}
        ]}],
        "bills": [
            {"bollette": [
                {"numeroBolletta": "private-invoice", "importoTotale": "12.34",
                 "consumo": "123.456", "pod": "private-pod", "unit": "kWh",
                 "dataEmissione": "20261201", "dataScadenza": "2026-12-30 00:00:00",
                 "dataPagamento": "private-value"},
                {"numeroBolletta": "another", "pod": "unmatched"}
            ], "supply_context": {"codicecontratto": "private-code"}},
        ],
    }).summary()
    assert result["supply_matches"] == {"unique": 1, "unmatched": 1}
    assert result["list_context_matches"] == {"unique": 1}
    assert result["units"] == {"kWh": 1, "missing": 1}
    assert result["decimal_places"]["amount"] == {"2": 1, "missing": 1}
    assert result["formats"]["issued"] == {"eight_digits": 1, "missing": 1}
    assert result["formats"]["due"] == {"iso_space_datetime": 1, "missing": 1}
    assert result["date_shapes"]["paid"] == {"AAAAAAA-AAAAA": 1, "missing": 1}
    assert "private" not in json.dumps(result)


def test_compact_calendar_and_decimal_parsing():
    from decimal import Decimal
    assert models.compact_date_report(["20261201", "20261231", "00000000"]) == {
        "valid_calendar_values": 2, "missing_or_zero": 1,
        "invalid_or_other": 0, "ambiguous_values": 0,
        "candidate_counts": {"YYYYMMDD": 2}, "common_layouts": ["YYYYMMDD"],
    }
    assert set(models.compact_date_candidates("01022026")) == {"DDMMYYYY", "MMDDYYYY"}
    assert models.compact_date_candidates("20260230") == {}
    assert models.decimal_value("12.34", 2) == Decimal("12.34")
    assert models.decimal_value("-10.5", 1) == Decimal("-10.5")
    assert models.decimal_value("1.234", 2) is None
    assert models.decimal_value("1,23", 2) is None


def test_normalized_invoice_properties():
    from datetime import date
    from decimal import Decimal
    invoice = models.parse_invoice({
        "numeroBolletta": "example", "importoTotale": "123.45",
        "consumo": "12.3", "dataEmissione": "20261201",
        "dataScadenza": "20261230", "dataPagamento": "00000000",
    })
    assert invoice.amount == Decimal("123.45")
    assert invoice.consumption == Decimal("12.3")
    assert invoice.issued == date(2026, 12, 1)
    assert invoice.due == date(2026, 12, 30)
    assert invoice.paid is None
    assert invoice.unit_raw is None
    assert invoice.currency_raw is None
    assert invoice.contract_id is None
    assert models.parse_invoice({"numeroBolletta": "x", "dataEmissione": "20260230"}).issued is None


def test_extended_contract_and_billing_metadata():
    from datetime import date
    from decimal import Decimal
    contract = models.parse_contract({
        "codiceContratto": "example", "stato": "Attivo", "tipoContratto": "E",
        "nomeOfferta": "Example offer", "freq_fatturazione": "Bimestrale",
        "dataInizioFornitura": "2023-01-01T04:00:00+01:00",
    })
    assert contract.active is True
    assert contract.billing_frequency == "Bimestrale"
    assert contract.start == date(2023, 1, 1)
    assert models.parse_contract({"codiceContratto": "x", "stato": "Cessato"}).active is False
    invoice = models.parse_invoice({
        "numeroBolletta": "000000123456", "periodoCompetenzaInizio": "20260101",
        "periodoCompetenzaFine": "20260228", "importoAperto": "0.0",
        "importoTotale": "12.34", "metodoPagamento": "U", "consumo": "0.0",
    })
    assert invoice.number == "000000123456"
    assert invoice.period_start == date(2026, 1, 1)
    assert invoice.period_end == date(2026, 2, 28)
    assert invoice.outstanding == Decimal("0.0")
    assert invoice.paid is None
    assert invoice.contract_id is None


def test_request_contract_provenance():
    capture = {"contracts": [{"contratti": [{"codiceContratto": "123", "pod": "sample"}]}],
               "bills": [{"request_contract_id": "123", "bollette": [
                   {"numeroBolletta": "001"},
                   {"numeroBolletta": "002", "codiceContratto": "456"}]}]}
    result = models.extract_invoices(capture)
    assert result.invoices[0].request_contract_id == "123"
    assert result.invoices[0].contract_id is None
    assert result.summary()["request_contract_matches"] == {"unique": 1, "conflicting": 1}


def test_recent_wallet_contract_and_payment():
    from decimal import Decimal
    import pytest
    row = {"numeroBolletta": "001", "codiceContrattoCommodity": "123",
           "importoPagamento": "15.50", "flagFatturaScontoAggiuntivo": False,
           "addebitoRicorrenteKO": "N", "numeroPianoRateizzazione": ""}
    capture = {"contracts": [{"contratti": [{"codiceContratto": "123", "pod": "sample"}]}],
               "bills": [{"bollette": [row, row]}]}
    result = models.extract_invoices(capture)
    invoice = result.invoices[0]
    assert invoice.contract_id == "123"
    assert invoice.payment_amount == Decimal("15.50")
    assert invoice.additional_discount_flag is False
    assert invoice.recurring_debit_failure_raw == "N"
    assert invoice.installment_plan_raw is None
    assert result.summary()["supply_matches"] == {"unique": 2}
    assert result.summary()["payment_amount_parseable"] == 2
    assert models.parse_invoice({**row, "codiceContratto": "123"}).contract_id == "123"
    with pytest.raises(ValueError):
        models.parse_invoice({**row, "codiceContratto": "456"})
