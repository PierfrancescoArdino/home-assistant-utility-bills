import asyncio
from pathlib import Path
import sys
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import edison_download as downloader
from edison_oauth import OAuthError


def capture(numbers):
    return {"contracts": [{"contratti": [{"codiceContratto": "123", "stato": "Attivo"}]}],
            "bills": [{"request_contract_id": "123",
                       "bollette": [{"numeroBolletta": n} for n in numbers]}]}


def mock_history(monkeypatch, numbers, complete=True):
    async def history(session, token, start, end, *, capture_out):
        capture_out.update(capture(numbers))
        return {"state": "ok", "invoice_rows": len(numbers), "all_reported_pages_received": complete}
    monkeypatch.setattr(downloader, "probe_history", history)


def test_document_plan():
    assert downloader.document_plan(capture(["0042", "0042", "0043"])) == [("123", "42"), ("123", "43")]


@pytest.mark.parametrize("numbers", [["0042", "42"], ["000"], ["../42"]])
def test_document_plan_rejects_bad_identifiers(numbers):
    with pytest.raises(ValueError):
        downloader.document_plan(capture(numbers))


def test_dry_run_and_download(monkeypatch, tmp_path):
    mock_history(monkeypatch, ["0042", "0043"])
    pdf = b"%PDF-1.4\nexample\n%%EOF\n"
    fetch = AsyncMock(return_value=pdf)
    monkeypatch.setattr(downloader, "fetch_pdf", fetch)
    inbox = tmp_path / "inbox"
    args = (None, "synthetic-token", "2024-12-16", "2026-12-16", inbox)
    report = asyncio.run(downloader.deliver(*args))
    assert report["document_candidates"] == 2
    assert not inbox.exists()
    fetch.assert_not_called()
    report = asyncio.run(downloader.deliver(*args, download=True))
    assert report["state"] == "ok" and report["downloaded"] == 2
    assert fetch.await_count == 2
    assert len(list(inbox.glob("*.pdf"))) == 1
    assert next(inbox.glob("*.pdf")).read_bytes() == pdf


def test_incomplete_history_stops(monkeypatch, tmp_path):
    mock_history(monkeypatch, ["0042"], complete=False)
    fetch = AsyncMock()
    monkeypatch.setattr(downloader, "fetch_pdf", fetch)
    report = asyncio.run(downloader.deliver(None, "synthetic-token", "2024-12-16",
                                            "2026-12-16", tmp_path, download=True))
    assert report["reason"] == "history_not_complete"
    fetch.assert_not_called()


def test_denial_stops_next_document(monkeypatch, tmp_path):
    mock_history(monkeypatch, ["0042", "0043"])
    fetch = AsyncMock(side_effect=OAuthError("http_403"))
    monkeypatch.setattr(downloader, "fetch_pdf", fetch)
    report = asyncio.run(downloader.deliver(None, "synthetic-token", "2024-12-16",
                                            "2026-12-16", tmp_path / "inbox", download=True))
    assert report["state"] == "stopped" and report["reason"] == "http_403"
    assert fetch.await_count == 1
