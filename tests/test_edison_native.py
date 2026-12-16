import asyncio
import base64
from datetime import date
from pathlib import Path
import sys
import types
from unittest.mock import AsyncMock

import pytest

pkg = types.ModuleType("utility_bills")
pkg.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/utility_bills")]
sys.modules.setdefault("utility_bills", pkg)
from utility_bills import edison_portal as ep
from utility_bills.portals import pull

DATA = {"contratti": [{"codiceContratto": "12", "pod": "IT001E12345678"},
                      {"codiceContratto": "13", "pdr": "12345678901234"}]}


def test_selected_only(monkeypatch):
    selected = ep.contracts(DATA)["13"]
    calls = []

    async def request(url, token, **kw):
        calls.append(url)
        if "contratti" in url:
            return DATA
        if kw.get("pdf"):
            return base64.b64encode(b"%PDF-1.4 invalid %%EOF")
        offset = 12 if "numPagina=1" in url else 0
        return {"numtotalebollette": 13, "bollette": [
            {"numeroBolletta": "00" + str(i)} for i in range(1+offset, min(offset+13,14))]}

    monkeypatch.setattr(ep, "request", request)
    client = ep.Edison({"token": "test"}, [selected], date.today().isoformat(), AsyncMock())

    async def run():
        seen = set()
        async for uid, record, pdf in pull(client, seen, isolate_invalid=True):
            assert record is None and pdf.startswith(b"%PDF-")
            seen.add(uid)
        assert len(seen) == 13
        assert not [x async for x in pull(client, seen)]
    asyncio.run(run())
    assert all("/13?" in url for url in calls if "verifiche" in url)
    assert sum("downloads" in url for url in calls) == 13
    assert all("codiceContratto=13" in url for url in calls if "downloads" in url)


def test_wrong_point(monkeypatch):
    monkeypatch.setattr(ep, "request", AsyncMock(side_effect=[
        DATA, {"numtotalebollette": 1, "bollette": [{"numeroBolletta": "7", "codiceContratto": "12"}]}]))
    client = ep.Edison({"token": "test"}, [ep.contracts(DATA)["13"]], date.today().isoformat(), AsyncMock())
    with pytest.raises(ValueError):
        asyncio.run(anext(client.bills()))


@pytest.mark.parametrize("rejected", [True, False])
def test_refresh_rotation(monkeypatch, rejected):
    secret = dict(client_id="sample", token="expired", refresh_token="old")
    save = AsyncMock()
    reply = ep.ReauthenticationRequired() if rejected else dict(
        token_type="Bearer", access_token="fresh", refresh_token="rotated")
    monkeypatch.setattr(ep, "request", AsyncMock(side_effect=[
        dict(issuer=ep.ISSUER, token_endpoint=ep.ISSUER + "/token"), reply]))
    if rejected:
        with pytest.raises(ep.ReauthenticationRequired):
            asyncio.run(ep.renew(secret, save))
        save.assert_awaited_once_with({})
    else:
        result = asyncio.run(ep.renew(secret, save))
        assert result["refresh_token"] == "rotated" and result["token"] == "fresh"
        save.assert_awaited_with(result)


def test_review_record(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(ep, "extract_contract", lambda *args: "IT001E12345678")
    monkeypatch.setattr(ep, "PdfReader", lambda stream: SimpleNamespace(
        pages=[SimpleNamespace(extract_text=lambda: "Edison 000123 123,45")]))
    bill = ep.RemoteBill("IT001E12345678", "electricity", "123", "12/123")
    row = dict(importototale="123.45", dataemissione="20260401", datascadenza="20260430",
               periodocompetenzainizio="20260301", periodocompetenzafine="20260331")
    result = ep.verified_record(bill, b"", row)
    assert result["amount_cents"] == 12345 and result["period_start"] == "2026-03-01"
    with pytest.raises(ValueError):
        ep.verified_record(bill, b"", dict(row, importototale="12.45"))
