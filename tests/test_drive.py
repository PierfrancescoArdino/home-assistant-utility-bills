"""Exercise the actual exporter and Drive v3 client against an in-memory transport."""
import asyncio
from copy import deepcopy
from hashlib import md5, sha256
from types import SimpleNamespace
import pytest
from test_modular_billing import configured, write, change, DAY, PDF
from test_sharing import invoice
from utility_bills import intake
from utility_bills.drive import API, UPLOAD, FOLDER, DriveClient, DriveError, desired, historical_candidates
from utility_bills.exporter import Exporter

ROUTE = {"new": "inbox", "paid": "paid", "criterion": "supplier"}


class Response:
    def __init__(self, status, value):
        self.status = status
        self.value = deepcopy(value)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def json(self):
        return self.value


class Google:
    def __init__(self):
        self.files = {}
        self.generated = self.uploads = self.moves = 0
        self.lose_reply = False

    async def async_request(self, method, url, *, params, allow_redirects, **args):
        assert not allow_redirects
        fid = url.rsplit("/", 1)[-1]
        if url == API + "/generateIds":
            self.generated += 1
            return Response(200, {"ids": [f"file-{self.generated}"]})
        if url == API and method == "POST":
            body = args["json"]
            if body["id"] in self.files:
                return Response(409, {})
            self.files[body["id"]] = dict(body)
            return Response(200, body)
        if url.startswith(UPLOAD):
            assert method == "PATCH" and params["uploadType"] == "media"
            self.uploads += 1
            self.files[fid]["md5Checksum"] = md5(args["data"], usedforsecurity=False).hexdigest()
            if self.lose_reply:
                self.lose_reply = False
                raise TimeoutError("Lost upload response")
        elif method == "PATCH" and "name" in args.get("json", {}):
            self.files[fid]["name"] = args["json"]["name"]
        elif method == "PATCH":
            assert self.files[fid]["parents"] == [params["removeParents"]]
            self.files[fid]["parents"] = [params["addParents"]]
            self.moves += 1
        return Response(200, self.files[fid]) if fid in self.files else Response(404, {})


class Coordinator:
    def __init__(self, db, tmp_path, remote):
        self.db = deepcopy(db)
        self.directory = tmp_path
        self.lock = asyncio.Lock()
        self.config_entry = SimpleNamespace(entry_id="ledger")
        drive = SimpleNamespace(data={"kind": "drive"}, runtime_data=remote)
        self.hass = SimpleNamespace(config_entries=SimpleNamespace(async_entries=lambda _: [drive]),
                                    async_add_executor_job=asyncio.to_thread)

    async def commit(self, updated):
        self.db = deepcopy(updated)


def test_lost_reply_restart_and_routing_reuses_one_file(tmp_path):
    async def scenario():
        db, sid = configured()
        db["drive_routes"]["*"] = ROUTE
        rec = invoice(due_cents=500)
        key = intake.reconcile(db, rec, None, "manual", "id", write)
        remote = Google()
        c = Coordinator(db, tmp_path, remote)
        exporter = Exporter(c)
        exporter.again = True
        await exporter.run()
        assert c.db["invoices"][key]["drive_export"]["state"] == "waiting_pdf"
        name = sha256(key.encode()).hexdigest() + ".pdf"
        (tmp_path / name).write_bytes(PDF)
        intake.reconcile(c.db, rec, PDF, "folder", "2", lambda *_: name)
        remote.lose_reply = True
        exporter.again = True
        await exporter.run()
        state = c.db["invoices"][key]["drive_export"]
        assert state["state"] == "error" and state["file_id"] == "file-1"
        assert remote.files["file-1"]["parents"] == ["inbox"]
        c = Coordinator(c.db, tmp_path, remote)
        client = DriveClient(remote)
        await Exporter(c).one(client, key)
        assert c.db["invoices"][key]["drive_export"]["state"] == "synced"
        change(c.db, key, "supplier_payment", amount_cents=499, date=DAY)
        await Exporter(c).one(client, key)
        assert remote.moves == 0
        change(c.db, key, "supplier_payment", amount_cents=500, date=DAY)
        await Exporter(c).one(client, key)
        assert remote.files["file-1"]["parents"] == ["paid"] and remote.moves == 1
        change(c.db, key, "supplier_payment", amount_cents=0, date=DAY, note="rettifica")
        await Exporter(c).one(client, key)
        assert remote.files["file-1"]["parents"] == ["inbox"] and remote.moves == 2
        assert remote.generated == remote.uploads == len(remote.files) == 1
    asyncio.run(scenario())


def test_scopes_and_historical_opt_in():
    db, sid = configured()
    key = intake.reconcile(db, invoice(), PDF, "folder", "1", write)
    row = db["invoices"][key]
    routes = {"*": ROUTE, sid: dict(ROUTE, new="other", criterion="reimbursed")}
    assert desired(row, routes) is None
    row["export_enabled"] = True
    assert desired(row, routes) == "other"
    change(db, key, "review", decision="approved")
    for pid, line in row["allocations"].items():
        assert desired(row, routes) == "other"
        change(db, key, "payment", property_id=pid, amount_cents=line["recoverable_cents"], date=DAY)
    assert desired(row, routes) == "paid"
    assert desired(row, {"*": ROUTE}) == "inbox"
    assert desired(row | {"status": "excluded"}, routes) is None
    db["drive_routes"] = {sid: ROUTE}
    incoming = invoice(contract_id="", number="incoming")
    new_key = intake.reconcile(db, incoming, PDF, "folder", "2", write)
    assert desired(db["invoices"][new_key], db["drive_routes"]) is None
    change(db, new_key, "allocation", supply_id=sid, apply_rule=True)
    assert desired(db["invoices"][new_key], db["drive_routes"]) == "inbox"


def test_history_preview_only_includes_newly_eligible_documents_in_that_route():
    db, sid = configured()
    existing = {"status": "approved", "supply_id": sid}
    already = existing | {"export_enabled": True}
    external = {"status": "review", "supply_id": None}
    db["drive_routes"][sid] = ROUTE
    db["invoices"] = {"one": existing, "two": already, "three": external,
                      "four": external | {"status": "excluded"}}
    assert list(historical_candidates(db, "*")) == [external]
    assert list(historical_candidates(db, sid)) == [existing]
    with pytest.raises(ValueError):
        list(historical_candidates(db, "missing"))


def test_invalid_destination_and_altered_remote_are_recoverable():
    async def scenario():
        remote = Google()
        client = DriveClient(remote)
        remote.files["writable"] = {"mimeType": FOLDER, "capabilities": {"canAddChildren": True}}
        await client.check_folder("writable")
        remote.files["readonly"] = {"mimeType": FOLDER, "capabilities": {"canAddChildren": False}}
        for value in ("readonly", "missing", "../folder"):
            with pytest.raises(ValueError):
                await client.check_folder(value)
        await client.ensure("id", "inbox", "ledger", "invoice.pdf", PDF)
        before = deepcopy(remote.files)
        with pytest.raises(DriveError):
            await client.ensure("id", "paid", "different-owner", "invoice.pdf", PDF)
        with pytest.raises(DriveError):
            await client.ensure("id", "paid", "ledger", "invoice.pdf", PDF + b" changed")
        assert remote.files == before
    asyncio.run(scenario())


def test_property_archive_follows_only_selected_share_and_competence_year():
    route = {"new": "unpaid", "paid": "paid", "criterion": "property:rented"}
    row = {"supply_id": "water", "export_enabled": True, "status": "approved",
           "amount_cents": 10000, "supplier_paid_cents": 10000, "utility": "water",
           "period_end": "2025-12-31", "issued": "2026-01-15",
           "allocations": {"rented": {"recoverable_cents": 5000, "received_cents": 2000},
                           "other": {"recoverable_cents": 5000, "received_cents": 0}}}
    assert desired(row, {"water": route}) == "unpaid/acqua/2025"
    row["allocations"]["rented"]["received_cents"] = 5000
    assert desired(row, {"water": route}) == "paid/acqua/2025"


def test_create_missing_year_and_recover_after_lost_create_reply():
    from unittest.mock import AsyncMock
    client = DriveClient(None)
    folder = {"id": "year", "name": "2027", "parents": ["water"], "mimeType": FOLDER}
    client.request = AsyncMock(side_effect=[
        {"files": [{"id": "water"}]}, {"files": []}, None, folder,
        {"files": [{"id": "water"}]}, {"files": [{"id": "year"}]},
    ])
    reserve = AsyncMock(return_value="year")
    for _ in range(2):
        assert asyncio.run(client.resolve_destination("paid/acqua/2027", reserve)) == "year"
    reserve.assert_awaited_once_with("water", "2027", client)
    create = client.request.await_args_list[2]
    assert create.args == ("POST", API)
    assert create.kwargs["json"] == folder


def test_archive_scope_prefers_supply_then_property_then_global():
    from utility_bills.drive import route_scope
    row = {"supply_id": "water", "property_id": "rented"}
    routes = {"*": ROUTE, "property:rented": ROUTE, "water": ROUTE}
    assert route_scope(row, routes) == "water"
    del routes["water"]
    assert route_scope(row, routes) == "property:rented"
    assert route_scope(dict(row, property_id="owner"), routes) == "*"


def test_statement_uses_only_approved_outstanding_property_share():
    from utility_bills.metrics import statement
    row = {"key": "bill", "issued": "2026-03-01", "status": "approved", "utility": "water",
           "amount_cents": 10000, "property_id": "rented", "provider": "aqp",
           "period_start": "2026-01-01", "period_end": "2026-02-28",
           "share_cents": 5000, "reimbursed_cents": 1234}
    db = {"properties": {"rented": {"name": "Casa"}}, "invoices": {
        "one": row, "two": dict(row, status="review"), "three": dict(row, property_id="other")}}
    report = statement(db,"rented")
    assert report["count"] == 1 and report["total_cents"] == 3766
    assert "37,66 €" in report["message"]


def test_custom_archive_path_and_invoice_override():
    from utility_bills.drive import validate_path_template, route_scope
    row = {"key": "bill", "supply_id": "electricity", "property_id": "rented",
           "export_enabled": True, "status": "approved", "amount_cents": 10000,
           "supplier_paid_cents": 10000, "utility": "electricity", "provider": "edison",
           "period_end": "2025-12-31", "issued": "2026-01-15",
           "allocations": {"rented": {"recoverable_cents": 5000, "received_cents": 0}}}
    base = {"new": "unpaid", "paid": "paid", "criterion": "property:rented"}
    routes = {"property:rented": base, "electricity": dict(base, path_template="condominio/{year}")}
    assert desired(row, routes) == "unpaid/condominio/2025"
    routes["invoice:bill"] = dict(base, path_template="extra/{provider}/{year}")
    assert route_scope(row, routes) == "invoice:bill"
    assert desired(row, routes) == "unpaid/extra/edison/2025"
    row["allocations"]["rented"]["received_cents"] = 5000
    assert desired(row, routes) == "paid/extra/edison/2025"
    routes["invoice:bill"]["path_template"] = ""
    assert desired(row, routes) == "paid"
    del routes["invoice:bill"]
    assert desired(row, routes) == "paid/condominio/2025"
    for path in ("../escape", "/absolute", "a//b", "{unknown}", "a/..", "a\\b"):
        with pytest.raises(ValueError):
            validate_path_template(path)


def test_drive_filename_template_renames_same_pdf(tmp_path):
    from utility_bills.drive import desired_filename, validate_filename_template
    async def scenario():
        db, sid = configured()
        db["drive_routes"]["*"] = ROUTE
        rec = invoice(original_filename="originale.pdf")
        key = intake.reconcile(db, rec, PDF, "manual", "name-test", write)
        name = sha256(key.encode()).hexdigest()+".pdf"
        db["invoices"][key]["document"] = name
        (tmp_path / name).write_bytes(PDF)
        remote = Google()
        c = Coordinator(db, tmp_path, remote)
        client = DriveClient(remote)
        await Exporter(c).one(client,key)
        assert remote.files["file-1"]["name"] == "originale.pdf"
        c.db["drive_routes"]["*"] = dict(ROUTE, filename_template="elettricità_{mese}_{anno}")
        row = c.db["invoices"][key]
        expected = desired_filename(row, c.db["drive_routes"])
        assert expected.startswith("elettricità_") and expected.endswith(".pdf")
        await Exporter(c).one(client,key)
        assert remote.files["file-1"]["name"] == expected
        assert remote.generated == remote.uploads == len(remote.files) == 1
        assert c.db["invoices"][key]["drive_export"]["name"] == expected
        c.db["drive_routes"]["invoice:"+key] = dict(ROUTE, filename_template="personalizzata")
        await Exporter(c).one(client,key)
        assert remote.files["file-1"]["name"] == "personalizzata.pdf"
        assert remote.uploads == 1
    asyncio.run(scenario())
    for bad in ("../file", "{unknown}", "folder/file", "file*"):
        with pytest.raises(ValueError):
            validate_filename_template(bad)
