"""Cross-module regressions against synthetic invoices and a 0.3.3 ledger."""
from copy import deepcopy
from datetime import date
from email.message import EmailMessage
from types import SimpleNamespace
import pytest
from test_core import PAGE
from test_sharing import registry, supply, invoice
from utility_bills import intake, parsers
from utility_bills.allocations import for_period, validate_rule, snapshot, supplier_state
from utility_bills.drive import desired
from utility_bills.management import apply, manual_record, query
from utility_bills.metrics import build_metrics
from utility_bills.registry import migrate_billing, migrate_registry_031
from utility_bills.supplies import save_supply, change_allocation

DAY = "2024-01-01"
PDF = b"%PDF-1.6 synthetic original"


def rule_data(mode="percent", members=(("tenant", 60, 100), ("owner", 40, 50)), **extra):
    return {"mode": mode, "effective": DAY, "members": [
        {"property_id": pid, "weight": weight, "recover": recover} for pid, weight, recover in members
    ], **extra}


def configured():
    db = registry()
    db.update(sources={}, source_health={})
    migrate_billing(db)
    sid = save_supply(db, supply())
    db["supplies"][sid]["rules"] = [validate_rule(rule_data(), db["properties"])]
    return db, sid


def write(key, pdf):
    assert pdf.startswith(b"%PDF-")
    return "private.pdf"


def change(db, key, op, **data):
    apply(db, key, op, data, actor="tester")


def test_approval_moves_cost_once_and_settlements_are_independent():
    db, sid = configured()
    key = intake.reconcile(db, invoice(amount_cents=12345, due_cents=10000), PDF, "folder", "one", write)
    row = db["invoices"][key]
    assert row["percent"] == "80.00"
    assert row["allocations"]["tenant"]["cost_cents"] == 7407
    assert row["allocations"]["owner"]["cost_cents"] == 4938
    summary = query(db)["totals"]
    assert (summary["cost"], summary["pending_cost"], summary["outstanding"]) == (0, 12345, 0)
    with pytest.raises(ValueError):
        change(db, key, "payment", property_id="tenant", amount_cents=1, date=DAY)
    change(db, key, "supplier_payment", amount_cents=2000, date=DAY)
    assert supplier_state(row) == "partial"
    change(db, key, "review", decision="approved")
    change(db, key, "payment", property_id="tenant", amount_cents=2500, date=DAY)
    change(db, key, "payment", property_id="owner", amount_cents=1000, date=DAY)
    m = build_metrics(db, date(2026, 11, 5))
    assert m["global"]["cost"] == m["global"]["managed_cost"] == m["supply"][sid]["year_cost"] == 12345
    assert m["property"]["owner"]["outstanding"] == 1469
    assert m["property"]["tenant"]["outstanding"] == 4907
    assert m["global"]["outstanding"] == 6376 and m["global"]["reimbursed"] == 3500
    with pytest.raises(ValueError):
        change(db, key, "payment", amount_cents=2, date=DAY)
    with pytest.raises(ValueError):
        change(db, key, "payment", property_id="tenant", amount_cents=2000, date=DAY)
    change(db, key, "payment", property_id="tenant", amount_cents=2000, date=DAY, note="rettifica")
    assert row["payments"][-1]["delta_cents"] == -500
    change(db, key, "supplier_payment", amount_cents=10000, date=DAY)
    assert supplier_state(row) == "paid"
    assert build_metrics(db, date(2025, 1, 1))["global"]["next_due"] is None
    with pytest.raises(ValueError):
        change(db, key, "remove", confirm=True)
    change(db, key, "archive")
    assert query(db)["totals"]["cost"] == 12345


@pytest.mark.parametrize("amount", [0, 1, -1, 2, -2, 10001, -10001])
@pytest.mark.parametrize("data", [
    rule_data("equal", (("a", 0, 100), ("b", 0, 0), ("c", 0, 40))),
    rule_data("millesimi", (("a", "123.4", 100), ("b", "271.6", 20)), external=True),
    rule_data("percent", (("a", "33.3333", "50"), ("b", "66.6667", "12.5"))),
])
def test_exact_signed_split_and_stable_rounding(amount, data):
    rule = validate_rule(data, {"a": {}, "b": {}, "c": {}})
    result = snapshot(amount, rule)
    lines = result["allocations"].values()
    assert sum(line["cost_cents"] for line in lines) + result["external_cents"] == amount
    assert all(abs(line["recoverable_cents"]) <= abs(line["cost_cents"]) for line in lines)
    reversed_data = dict(data, members=list(reversed(data["members"])))
    assert snapshot(amount, validate_rule(reversed_data, {"a": {}, "b": {}, "c": {}})) == result


@pytest.mark.parametrize("data", [
    rule_data(members=(("tenant", 50, 0),)), rule_data(members=(("tenant", 101, 100),)),
    rule_data(members=(("tenant", 50, 100), ("tenant", 50, 0))),
    rule_data(members=(("missing", 100, 100),)), rule_data(members=(("tenant", 100, "NaN"),)),
])
def test_invalid_split(data):
    with pytest.raises(ValueError):
        validate_rule(data, registry()["properties"])


def test_effective_rules_require_choice_on_crossing_and_preserve_saved_rows():
    db, sid = configured()
    rec = invoice()
    key = intake.reconcile(db, rec, None, "manual", "a", write)
    row = db["invoices"][key]
    original = deepcopy(row["allocations"])
    rules = db["supplies"][sid]["rules"]
    rules.append(validate_rule(rule_data("equal", effective=rec["period_end"]), db["properties"]))
    assert row["allocations"] == original
    assert for_period(rec, rules)["rule_conflict"]
    change_allocation(db, key, supply_id=sid, apply_rule=True)
    assert "allocations" not in row and row["rule_conflict"]
    with pytest.raises(ValueError):
        change(db, key, "review", decision="approved")
    with pytest.raises(ValueError):
        change_allocation(db, key, percent=20)
    change(db, key, "split", **rule_data("equal"))
    change(db, key, "review", decision="approved")
    assert not row["rule_conflict"] and row["allocations"] != original
    with pytest.raises(ValueError):
        change(db, key, "split", **rule_data())


def test_same_invoice_from_four_sources_with_late_pdf_and_tombstone():
    db, sid = configured()
    rec = invoice()
    key = intake.reconcile(db, rec, None, "manual", "one", write)
    for source in ["imap", "folder", "myaqp"]:
        assert intake.reconcile(db, rec, PDF, source, "one", write) == key
    row = db["invoices"][key]
    assert row["document"] and len(row["source_refs"]) == 4 and len(db["invoices"]) == 1
    with pytest.raises(ValueError, match="Conflicting"):
        intake.reconcile(db, rec | {"amount_cents": 10}, PDF, "folder", "bad", write)
    change(db, key, "remove", confirm=True)
    intake.reconcile(db, rec, PDF, "imap", "again", write)
    assert not db["invoices"] and len(db["removed"]) == 1
    change(db, key, "restore")
    assert len(db["invoices"][key]["source_refs"]) == 5


def test_manual_selection_contract_and_distinct_amount_due():
    db, sid = configured()
    data = dict(provider="windtre", utility="electricity", number="ABC-1", issued=DAY,
                due=DAY, period_start=DAY, period_end=DAY, amount="10,10", due_amount="2,50", supply_id=sid)
    rec, allocation = manual_record(data, db["supplies"])
    assert (rec["amount_cents"], rec["due_cents"], allocation["supply_id"]) == (1010, 250, sid)
    assert rec["contract_id"] == db["supplies"][sid]["contract_id"]
    with pytest.raises(ValueError):
        manual_record(data | {"contract_id": "IT999E99999999"}, db["supplies"])


def test_empty_install_and_additive_migration_preserve_legacy_cents_and_sources():
    initial = migrate_registry_031({"invoices": {}, "removed": {}, "supplies": {}}, {})
    migrate_billing(initial)
    assert initial["sources"] == initial["drive_routes"] == {}
    legacy = registry()
    legacy.update(seen=["legacy:9:15"], sources={"legacy": {"name": "mail", "active": True}},
                  source_health={}, errors={"legacy:9:2": "failed"})
    row = dict(invoice(amount_cents=10001), key="old", percent="33.33", share_cents=3334,
               reimbursed_cents=123, property_id="tenant", status="approved", shared_costs={
                   "owner": {"percent": "66.67", "cost_cents": 6667}}, document="saved.pdf")
    legacy["invoices"]["old"] = row
    legacy["removed"]["gone"] = deepcopy(row) | {"key": "gone"}
    before = deepcopy(legacy)
    migrate_billing(legacy)
    for coll in ("invoices", "removed"):
        for key, old in before[coll].items():
            assert legacy[coll][key] == old | {"supplier_paid_cents": None, "export_enabled": False}
    for key in ("errors", "seen", "sources", "properties"):
        assert legacy[key] == before[key]
    assert query(legacy)["totals"]["outstanding"] == 3211
    assert query(legacy, property_id="owner")["totals"]["cost"] == 6667
    migrated = deepcopy(legacy)
    migrate_billing(legacy)
    assert legacy == migrated


def test_pdf_and_email_use_same_parser_and_unknown_pdf_remains_available(tmp_path, monkeypatch):
    class Page:
        def extract_text(self, **kwargs):
            return PAGE + "\nContratto 01234567"
    monkeypatch.setattr(parsers, "PdfReader", lambda *_: SimpleNamespace(pages=[Page()]))
    (tmp_path / "invoice.pdf").write_bytes(PDF)
    source = {"kind": "folder"}
    [(uid, content)] = intake.read_source(source, set(), tmp_path)
    assert not intake.read_source(source, {uid}, tmp_path)
    msg = EmailMessage()
    msg["Subject"] = "Documento disponibile"
    msg.set_content("In allegato")
    msg.add_attachment(PDF, maintype="application", subtype="pdf", filename="fattura.pdf")
    folder_record, folder_pdf = intake.decode(source, content)
    mail_record, mail_pdf = intake.decode({}, msg.as_bytes())
    assert mail_record.pop('original_filename') == 'fattura.pdf'
    assert (folder_record, folder_pdf) == (mail_record, mail_pdf)
    assert intake.read_source(source, set(), tmp_path, True)[0][2] == 'invoice.pdf'
    monkeypatch.setattr(parsers, "PdfReader", lambda *_: SimpleNamespace(pages=[
        SimpleNamespace(extract_text=lambda **_: "Un altro layout")]))
    with pytest.raises(parsers.ParseError):
        intake.decode(source, content)
    assert intake.candidate_pdf(source, content) == intake.candidate_pdf({}, msg.as_bytes()) == PDF
