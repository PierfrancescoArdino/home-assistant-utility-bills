import sys
import types
from pathlib import Path
from decimal import Decimal
from email.message import EmailMessage
import pytest

# Test pure Python modules without importing Home Assistant runtime.
pkg = types.ModuleType('utility_bills')
pkg.__path__ = [str(Path(__file__).resolve().parents[1] / 'custom_components/utility_bills')]
sys.modules['utility_bills'] = pkg
from utility_bills.parsers import windtre, aqp, ParseError, share_cents, parse_message
from utility_bills.ledger import ingest, totals, review, reimburse

BODY = '''N° Cliente N°Bolletta Data Emissione 000001 9126000000001 05/11/2026
Totale da pagare 100,15 € (05/12/2026)
Consumi reali 150 kWh 01/10/2026 - 31/10/2026'''
SUBJECT='La tua bolletta Luce: [9126000000001]'
PAGE='''Acquedotto Pugliese   Fattura n. 00126000000001
Del 01/12/2026   Scadenza 31/12/2026
IMPORTO DA PAGARE    € 100,15   Dati fiscali

entro il 31/12/2026
Periodo dal 01/09/2026 al 01/12/2026 - Conguaglio e Acconto
Totale fattura € 100,15'''

def test_windtre():
    r=windtre(SUBJECT,BODY)
    assert (r['amount_cents'],r['due'],r['period_start'],r['consumption'])==(10015,'2026-12-05','2026-10-01','150')

def test_gas():
    r=windtre(SUBJECT.replace('Luce','Gas'),BODY.replace('reali 150 kWh','stimati 12 Smc'))
    assert (r['utility'],r['reading_type'],r['consumption_unit'])==('gas','stimati','Smc')

def test_aqp():
    r=aqp('MyAQP - Fattura Online n. 00126000000001',PAGE)
    assert (r['amount_cents'],r['due'],r['reading_type'])==(10015,'2026-12-31','Conguaglio e Acconto')

def test_aqp_conflict():
    row = aqp('AQP Facile - Fattura Online', PAGE.replace('Totale fattura € 100,15', 'Totale fattura € 110,15'))
    assert (row['amount_cents'], row['due_cents']) == (11015, 10015)
    with pytest.raises(ParseError):
        aqp('', PAGE + '\nTotale fattura € 110,15')

def test_missing_fields():
    with pytest.raises(ParseError): windtre(SUBJECT,BODY.replace('Totale da pagare','Importo diverso'))

def test_email():
    msg=EmailMessage(); msg['Subject']=SUBJECT; msg.set_content(BODY); msg.add_attachment(b'%PDF-test',maintype='application',subtype='pdf',filename='invoice.pdf')
    r,pdf=parse_message(msg.as_bytes()); assert r['amount_cents']==10015 and pdf==b'%PDF-test'

def test_html_email():
    msg=EmailMessage(); msg['Subject']=SUBJECT; msg.set_content('<html><body>'+BODY.replace('\n','<br>')+'</body></html>',subtype='html'); msg.add_attachment(b'%PDF-test',maintype='application',subtype='pdf',filename='invoice.pdf')
    assert parse_message(msg.as_bytes())[0]['amount_cents']==10015

def test_ledger():
    r=windtre(SUBJECT,BODY); ledger={}
    assert ingest(ledger,r,50)
    assert not ingest(ledger,r,100)
    k=next(iter(ledger))
    assert totals(ledger)['review']==5008 and totals(ledger)['outstanding']==0
    review(ledger,k,'approved'); reimburse(ledger,k,1000)
    assert totals(ledger)['outstanding']==4008
    with pytest.raises(ValueError): reimburse(ledger,k,5009)
    with pytest.raises(ValueError): review(ledger,k,'excluded')
    reimburse(ledger,k,5008); assert totals(ledger)['outstanding']==0

def test_unsupported():
    msg=EmailMessage(); msg['Subject']='Completamento Operazione'; msg.set_content('OTP')
    with pytest.raises(ParseError): parse_message(msg.as_bytes())

def test_rounding():
    assert share_cents(10015,50)==5008


def test_legacy_aqp_octet_stream(monkeypatch):
    from utility_bills import parsers
    from types import SimpleNamespace
    monkeypatch.setattr(parsers, 'PdfReader', lambda *args: SimpleNamespace(
        pages=[SimpleNamespace(extract_text=lambda **kwargs: PAGE)]))
    msg=EmailMessage()
    msg['Subject']='AQP Facile - Fattura Online'
    msg.set_content('Fattura allegata')
    msg.add_attachment(b'%PDF-test',maintype='application',subtype='octet-stream',filename='invoice.PDF')
    record,pdf=parse_message(msg.as_bytes())
    assert record['provider']=='aqp' and record['amount_cents']==10015 and pdf==b'%PDF-test'


def test_octet_stream_invalid_pdf():
    msg=EmailMessage()
    msg['Subject']='AQP Facile - Fattura Online'
    msg.set_content('Fattura allegata')
    msg.add_attachment(b'not a PDF',maintype='application',subtype='octet-stream',filename='invoice.pdf')
    with pytest.raises(ParseError): parse_message(msg.as_bytes())


@pytest.mark.parametrize("unit,utility,offer", [
    ("kWh", "electricity", ""),
    ("Smc", "gas", "• Scadenza condizioni economiche della tua offerta: 01/01/2027 "),
])
def test_windtre_document(unit, utility, offer):
    from utility_bills.parsers import windtre_pdf
    page = (f"WINDTRE IMPORTO DA PAGARE CONSUMI FATTURATI SCADENZA\n"
            f"1.012,07 € 15,8 {unit} 05/12/2026 N. 00123 del 05/11/2026 "
            f"{offer}Periodo 01/10/2026 – 31/10/2026 Numero fattura elettronica")
    r = windtre_pdf(page)
    assert (r["number"], r["utility"], r["amount_cents"]) == ("00123", utility, 101207)
    assert (r["period_end"], r["due"], r["consumption"]) == ("2026-10-31", "2026-12-05", "15,8")
    for invalid in [page + " " + page, page.replace("SCADENZA", ""), page.replace("31/10", "30/09")]:
        with pytest.raises(ParseError):
            windtre_pdf(invalid)


def test_portal_import(monkeypatch):
    import asyncio
    from utility_bills import portals
    from utility_bills.intake import reconcile
    row = dict(windtre(SUBJECT, BODY), contract_id="IT001E00000001")
    monkeypatch.setattr(portals, "parse_pdf", lambda pdf: row.copy())

    class Client:
        provider = "windtre"
        contract = row["contract_id"]
        downloads = 0
        data = b"%PDF-test"

        async def bills(self):
            for _ in range(2):
                yield portals.RemoteBill(self.contract, "electricity", row["number"], "a")

        async def download(self, bill, *, max_bytes):
            self.downloads += 1
            return self.data

    client = Client()
    async def fetch(seen):
        return [item async for item in portals.pull(client, seen)]

    item, = asyncio.run(fetch(set()))
    assert not asyncio.run(fetch({item[0]})) and client.downloads == 1
    db = {"supplies": {}, "invoices": {}}
    key = portals.store_bill(db, "portal1", item, lambda *_: "test.pdf")
    assert db["invoices"][key]["status"] == "review"
    assert totals(db["invoices"])["outstanding"] == 0
    assert reconcile(db, row, client.data, "imap1", "m", None) == key
    assert len(db["invoices"]) == 1
    client.contract = "IT001E99999999"
    with pytest.raises(ParseError, match="identities"):
        asyncio.run(fetch(set()))
    client.data = b"<html>Login</html>"
    with pytest.raises(ParseError, match="Invalid portal PDF"):
        asyncio.run(fetch(set()))


def test_scheduled_portal_poll(monkeypatch, tmp_path):
    import asyncio
    import importlib
    from utility_bills import portals

    # Exercise the actual coordinator without starting Home Assistant.
    for suffix in ("", ".helpers", ".helpers.storage", ".util", ".helpers.update_coordinator"):
        name = "homeassistant" + suffix
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    sys.modules["homeassistant.helpers.storage"].Store = object
    sys.modules["homeassistant.util"].dt = None
    module = sys.modules["homeassistant.helpers.update_coordinator"]
    module.DataUpdateCoordinator = object
    module.UpdateFailed = Exception
    coordinator = importlib.import_module("utility_bills.coordinator").BillsCoordinator
    instance = coordinator.__new__(coordinator)
    instance.lock = asyncio.Lock()
    instance.sync_lock = asyncio.Lock()
    instance.directory = tmp_path
    instance.portal_clients = {}
    instance.db = dict(sources={}, source_health={}, invoices={}, supplies={},
                       errors={}, candidates={}, seen=[])
    async def commit(updated):
        instance.db = updated
    instance.commit = commit
    instance.hass = types.SimpleNamespace(async_add_executor_job=asyncio.to_thread)
    instance.exporter = types.SimpleNamespace(schedule=lambda: None)
    instance.snapshot = lambda: instance.db
    row = dict(windtre(SUBJECT, BODY), contract_id="IT001E00000001")
    monkeypatch.setattr(portals, "parse_pdf", lambda pdf: row.copy())

    class Client:
        provider = "windtre"
        expired = False
        calls = 0
        downloads = 0

        async def bills(self):
            self.calls += 1
            if self.expired:
                raise portals.ReauthenticationRequired()
            for number in ("wrong", row["number"]):
                yield portals.RemoteBill(row["contract_id"], "electricity", number, number)

        async def download(self, bill, *, max_bytes):
            self.downloads += 1
            return b"%PDF-test" + bill.number.encode()

    async def check():
        client = Client()
        await instance.bind_portal("account1", "WINDTRE", client)
        db = await instance._refresh_sources()
        assert len(db["errors"]) == len(db["candidates"]) == 1
        assert len(db["seen"]) == 2
        invoice, = db["invoices"].values()
        assert invoice["status"] == "review"
        assert db["source_health"]["account1"]["state"] == "ok"
        await instance._refresh_sources()
        assert client.downloads == 2
        client.expired = True
        await instance._refresh_sources()
        db = await instance._refresh_sources()
        assert client.calls == 3
        assert db["source_health"]["account1"]["state"] == "auth_required"
        client.expired = False
        await instance.bind_portal("account1", "WINDTRE", client)
        db = await instance._refresh_sources()
        assert db["source_health"]["account1"]["state"] == "ok"
        assert client.downloads == 2
    asyncio.run(check())


def test_portal_summary_matches_pdf_without_settling_tenant(monkeypatch):
    from dataclasses import replace
    from utility_bills import portals
    row = dict(windtre(SUBJECT, BODY), contract_id="IT001E00000001")
    monkeypatch.setattr(portals, "parse_pdf", lambda pdf: row.copy())
    bill = portals.RemoteBill(row["contract_id"], "electricity", row["number"],
                              "doc", 10015, "2026-12-05", True)
    pdf = b"%PDF-test"
    for mismatch in (replace(bill, amount_cents=0), replace(bill, due="2026-12-06"),
                     replace(bill, contract="3000000000")):
        with pytest.raises(ParseError):
            portals.validate_document("windtre", mismatch, pdf)
    record = portals.validate_document("windtre", bill, pdf)
    db = {"supplies": {}, "invoices": {}}
    key = portals.store_bill(db, "portal", ("uid", record, pdf), lambda *_: "test.pdf")
    saved = db["invoices"][key]
    assert saved["portal_paid_at_import"] is True
    assert saved["supplier_paid_cents"] is None
    assert saved["status"] == "review" and saved["reimbursed_cents"] == 0
    # An older bill deliberately removed from the ledger stays removed.
    db["removed"] = {key: db["invoices"].pop(key)}
    assert portals.store_bill(db, "portal", ("again", record, pdf), None) == key
    assert not db["invoices"] and key in db["removed"]


def test_windtre_rolling_history():
    from utility_bills.bands import history
    table = "DIC GEN\n2025 2026\nF1 10 20\nF2 12 30\nF3 15 40"
    assert history(table, "2026-01", 90) == {"2025-12": [10,12,15], "2026-01": [20,30,40]}
    for invalid in [table.replace("DIC","NOV"), table.replace("F2","F1"),
                    table.replace("30", "31"), table+"\n"+table, table.replace("F2 12 30", "F2 12")]:
        assert not history(invalid, "2026-01", 90)
    assert not history(table, "2025-12", 37)
