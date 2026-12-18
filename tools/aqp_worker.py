"""Owner-local billing process. Home Assistant receives validated PDFs only."""
import argparse
import asyncio
import hashlib
import json
import logging
from pathlib import Path
import time

if __package__:
    from . import aqp_http_probe as probe
else:
    import aqp_http_probe as probe
from _aqp_local import aqp_manager as bridge, portals
from _aqp_local.supplies import normalize_contract


class CheckedPortal(probe.portal.MyAQP):
    """Stop before history if the portal changed any observed identity."""

    async def discover(self):
        rows = await super().discover()
        if self.schema.records != self.expected:
            raise portals.ReauthenticationRequired()
        return rows


class Worker:
    def __init__(self, path, *, once=False, historical=False):
        self.path = path
        self.once = once
        self.historical = historical
        self.available = {}
        self.next_check = self.next_sync = self.next_report = 0
        self.last_request = self.previous = None
        self.last_state = None
        self.last_ok = None
        self.seen = {}
        self.status = "waiting_selection"

    def publish(self, state):
        bridge.save_json(self.path / "connection.json", dict(
            state=state, checked=time.time(), available=sorted(self.available),
            last_success=self.last_ok))
        if self.last_state != state:
            print(json.dumps({"stato": state, "forniture": len(self.available)}), flush=True)
            self.last_state = state
        self.status = state

    async def ready(self, access, schema, session, expected, selection):
        self.available = {bridge.fingerprint(c): c for c in expected}
        self.client = CheckedPortal(access, schema, [])
        self.client.expected = expected
        self.session = session
        self.reference = (normalize_contract(selection[0]["params"]["numeroContratto"]),
                          str(selection[1]["params"]["fattura"]))
        self.publish("waiting_selection")
        while True:
            try:
                await self.step(time.monotonic())
            except portals.ReauthenticationRequired:
                self.publish("auth_required")
                raise
            except (OSError, ValueError, KeyError, TypeError, RuntimeError, TimeoutError,
                    probe.aiohttp.ClientError):
                self.publish("error")
                if self.once:
                    raise
                await asyncio.sleep(60)
                continue
            if self.once or self.status == "paused":
                return
            await asyncio.sleep(15)

    async def step(self, now):
        selected, request = bridge.selection(self.path, self.available)
        if not selected and request is not None:
            self.publish("paused")
            return
        if now >= self.next_check:
            await self.client.access.check_authenticated()
            remaining = await probe.portal._session_remaining(self.session)
            if selected and remaining <= probe.portal.SESSION_RENEW_THRESHOLD:
                renewed = await probe.portal._session_remaining(self.session, renew=True)
                confirmed = await probe.portal._session_remaining(self.session)
                if min(renewed, confirmed) <= probe.portal.SESSION_RENEW_THRESHOLD:
                    raise RuntimeError("Renewal not confirmed")
            self.next_check = now + bridge.TICK
        if not selected:
            self.publish("waiting_selection")
            return
        if selected != self.previous or request != self.last_request or now >= self.next_sync:
            self.publish("syncing")
            self.client.selected = frozenset(self.available[k] for k in selected)
            self.client.confirmed_history = self.client.selected
            await self.download(selected)
            self.previous = selected
            self.last_request = request
            self.last_ok = time.time()
            self.next_sync = now + bridge.BILL_INTERVAL
        if self.status != "ok" or now >= self.next_report:
            self.publish("ok")
            self.next_report = now + 300

    async def download(self, selected):
        known = set()
        for key in selected:
            path = self.path / (key + ".cursor")
            if path.exists():
                data = bridge.read_json(path)
                ids = data["seen"]
                if not isinstance(ids, list) or not all(isinstance(uid, str) and len(uid)==64 for uid in ids):
                    raise ValueError("Bad cursor")
                self.seen[key] = set(ids)
            known.update(self.seen.get(key, ()))
            baseline = self.path / (key + ".initial.cursor")
            if baseline.exists() and not self.historical:
                known.update(bridge.read_json(baseline)["skipped"])
                self.seen.setdefault(key, set())
        if not self.historical and any(key not in self.seen for key in selected):
            # Baseline only on the first scan. Keep the manually verified bill pending.
            initial = {k: set() for k in selected if k not in self.seen}
            async for bill in self.client.bills():
                key = bridge.fingerprint(bill.contract)
                if key in initial and (bill.contract, bill.number) != self.reference:
                    initial[key].add(portals.bill_uid("aqp", bill))
            for key, ids in initial.items():
                bridge.save_json(self.path / (key + ".initial.cursor"), {"skipped": sorted(ids)})
                self.seen.setdefault(key, set())
                known.update(ids)
        async for uid, record, pdf in portals.pull(self.client, known, limit=25):
            key = bridge.fingerprint(record["contract_id"])
            if key not in selected:
                raise ValueError("MyAQP selection changed")
            current, _ = bridge.selection(self.path, self.available)
            if current != selected:
                raise ValueError("MyAQP selection changed")
            target = self.path / (key + "-" + hashlib.sha256(pdf).hexdigest() + ".pdf")
            if not target.exists():
                bridge.write_private(target, pdf)
            elif target.is_symlink() or target.stat().st_size != len(pdf) or target.read_bytes() != pdf:
                raise ValueError("MyAQP file mismatch")
            self.save_cursor(key, self.seen.get(key, set()) | {uid})

    def save_cursor(self, key, ids):
        bridge.save_json(self.path / (key + ".cursor"), {"seen": sorted(ids)})
        self.seen[key] = ids


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inbox", required=True, type=Path)
    parser.add_argument("--chromium")
    parser.add_argument("--resume-state", type=Path)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--history", action="store_true", help="Include previous invoices")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    if args.inbox.name != "aqp_http" or args.inbox.is_symlink() or not args.inbox.is_dir():
        parser.error("Indica la sottocartella privata aqp_http già creata da Home Assistant.")
    worker = Worker(args.inbox, once=args.once, historical=args.history)
    try:
        if args.resume_state:
            report = probe.resume(args.resume_state, False, on_ready=worker.ready)
        else:
            report = probe.run(args.chromium, False, 300, independent=True, pdf=True,
                               on_ready=worker.ready)
        if report["esito"] == "http_verificato_con_aiohttp":
            return int(worker.status not in {"ok", "paused"})
        worker.publish("auth_required" if report["esito"] == "accesso_richiesto" else "error")
    except KeyboardInterrupt:
        worker.publish("paused")
        return 0
    except Exception:
        print("Verifica accesso locale, dipendenze e cartella privata.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
