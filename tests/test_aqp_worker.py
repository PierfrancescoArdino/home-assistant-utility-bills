"""Owner-local worker with synthetic bills. No browser, real account or portal."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from tools import aqp_worker as worker

bridge = worker.bridge
portal = worker.probe.portal
portals = worker.portals


class SyntheticClient:
    provider = "aqp"
    def __init__(self):
        self.access = AsyncMock()
        self.rows = ["600000", "600001"]
        self.downloads = []
        self.listed = 0

    async def bills(self):
        self.listed += 1
        for number in self.rows:
            yield portals.RemoteBill("00123", "water", number, number)

    async def download(self, bill, *, max_bytes):
        self.downloads.append(bill.number)
        return b"%PDF-" + bill.number.encode() + b"\n%%EOF"


def validate(provider, bill, pdf):
    return {"provider": provider, "contract_id": bill.contract, "number": bill.number}


class TestWorker(IsolatedAsyncioTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.key = bridge.fingerprint("00123")
        self.w = worker.Worker(self.folder)
        self.w.client = SyntheticClient()
        self.w.reference = ("00123", "600000")
        self.w.available = {self.key: "00123"}
        self.w.session = object()
        self.timer = AsyncMock(return_value=7000)
        for obj, attr, mock in [(portal, "_session_remaining", self.timer),
                                (portals, "validate_document", validate)]:
            p = patch.object(obj, attr, mock)
            p.start()
            self.addCleanup(p.stop)

    def select(self):
        bridge.configure(self.folder, [self.key], True)

    async def test_confirmation_first_sync_interval_manual_and_pause(self):
        await self.w.step(0)
        self.assertEqual(self.w.status, "waiting_selection")
        self.assertEqual(self.w.client.listed, 0)
        self.select()
        await self.w.step(15)
        self.assertEqual(self.w.client.downloads, ["600000"])
        self.assertEqual(len(bridge.invoice_files(self.folder, set(), [self.key])[0]), 1)
        self.w.client.rows.append("600002")
        await self.w.step(900)
        self.assertEqual(self.timer.await_count, 2)
        self.assertEqual(self.w.client.downloads, ["600000"])
        await self.w.step(15 + bridge.BILL_INTERVAL)
        self.assertEqual(self.w.client.downloads, ["600000", "600002"])
        self.w.client.rows.append("600003")
        self.select()
        await self.w.step(30 + bridge.BILL_INTERVAL)
        self.assertEqual(self.w.client.downloads[-1], "600003")
        self.w.seen.clear()
        self.select()
        await self.w.step(45 + bridge.BILL_INTERVAL)
        self.assertEqual(len(self.w.client.downloads), 3)
        bridge.configure(self.folder, [])
        await self.w.step(60 + bridge.BILL_INTERVAL)
        self.assertEqual(self.w.status, "paused")
        self.assertNotIn("00123", (self.folder/"connection.json").read_text())

    async def test_renewal_and_denial(self):
        self.select()
        self.timer.side_effect = [3400, 7200, 7199, portals.ReauthenticationRequired()]
        await self.w.step(0)
        self.assertEqual(self.timer.await_count, 3)
        with self.assertRaises(portals.ReauthenticationRequired):
            await self.w.step(900)
        self.assertEqual(self.timer.await_count, 4)

    async def test_error_does_not_consume_document(self):
        self.select()
        with patch.object(bridge, "write_private", side_effect=OSError()):
            with self.assertRaises(OSError):
                await self.w.step(0)
        self.assertEqual(self.w.seen, {})
        await self.w.step(15)
        self.assertEqual(len(list(self.folder.glob("*.pdf"))), 1)

    async def test_mismatch_and_unconfirmed_renewal(self):
        bridge.configure(self.folder, [bridge.fingerprint("00456")])
        with self.assertRaises(ValueError):
            await self.w.step(0)
        self.select()
        self.timer.return_value = 55
        with self.assertRaises(RuntimeError):
            await self.w.step(15)
        self.assertEqual(self.w.client.downloads, [])

    async def test_history_and_file_integrity(self):
        self.select()
        self.w.historical = True
        await self.w.step(0)
        self.assertEqual(len(self.w.client.downloads), 2)
        next(self.folder.glob("*.pdf")).write_bytes(b"bad")
        good, invalid = bridge.invoice_files(self.folder, set(), [self.key])
        self.assertTrue(invalid)
        self.assertEqual(len(good), 1)

    async def test_history_can_be_enabled_later(self):
        self.select()
        await self.w.step(0)
        self.w.historical = True
        self.select()
        await self.w.step(15)
        self.assertEqual(self.w.client.downloads, ["600000", "600001"])

    async def test_nonempty_selection_changes_during_download(self):
        self.select()
        def changed(provider, bill, pdf):
            bridge.configure(self.folder, [])
            return validate(provider, bill, pdf)
        with patch.object(portals, "validate_document", changed):
            with self.assertRaises(ValueError):
                await self.w.step(0)
        self.assertFalse(list(self.folder.glob("*.pdf")))
