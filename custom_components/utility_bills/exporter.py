"""Persist the Drive ID before I/O and reconcile against the latest ledger state."""
import asyncio
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from .drive import DriveClient, DriveError, desired, desired_filename
from .intake import MAX_PDF


def drive_entry(hass):
    for entry in hass.config_entries.async_entries("utility_bills"):
        if entry.data.get("kind") == "drive" and getattr(entry, "runtime_data", None):
            return entry
    return None


def read_original(directory, key, filename):
    expected = sha256(key.encode()).hexdigest() + ".pdf"
    path = Path(directory) / expected
    if filename != expected or path.is_symlink() or not 0 < path.stat().st_size <= MAX_PDF:
        raise ValueError("Original PDF unavailable")
    return path.read_bytes()


class Exporter:
    def __init__(self, coordinator):
        self.c = coordinator
        self.task = None
        self.again = False

    def schedule(self):
        if not self.c.db.get("drive_routes") or not drive_entry(self.c.hass):
            return
        self.again = True
        if self.task is None or self.task.done():
            self.task = self.c.config_entry.async_create_background_task(self.c.hass, self.run(), "Utility Bills Drive")

    async def run(self):
        while self.again:
            self.again = False
            entry = drive_entry(self.c.hass)
            if entry is None:
                return
            client = DriveClient(entry.runtime_data)
            for key in list(self.c.db["invoices"]):
                try:
                    async with asyncio.timeout(90):
                        await self.one(client, key)
                except DriveError as exc:
                    await self.mark(key, state="error", error=str(exc))
                except Exception:
                    await self.mark(key, state="error", error="Drive unavailable; check access and retry")

    async def mark(self, key, **values):
        async with self.c.lock:
            row = self.c.db["invoices"].get(key)
            if row is None:
                return
            old = row.get("drive_export", {})
            if all(old.get(k) == v for k,v in values.items()):
                return
            updated = deepcopy(self.c.db)
            updated["invoices"][key].setdefault("drive_export", {}).update(values)
            await self.c.commit(updated)

    async def reserve_folder(self, parent, name, client):
        key = parent + "/" + name
        existing = self.c.db.get("drive_folder_ids", {}).get(key)
        if existing:
            return existing
        fid = await client.generate_id()
        async with self.c.lock:
            updated = deepcopy(self.c.db)
            ids = updated.setdefault("drive_folder_ids", {})
            if key in ids:
                return ids[key]
            ids[key] = fid
            await self.c.commit(updated)
        return fid

    async def one(self, client, key):
        row = self.c.db["invoices"].get(key)
        if not row:
            return
        parent = desired(row, self.c.db["drive_routes"])
        if not parent:
            return
        if not row.get("document"):
            await self.mark(key, state="waiting_pdf")
            return
        export = row.get("drive_export", {})
        name = desired_filename(row, self.c.db["drive_routes"])
        if export.get("state") == "synced" and export.get("parent") == parent and export.get("name", name) == name:
            # Old entries have no recorded name. Preserve the existing default
            # until a custom template (or original name) explicitly changes it.
            from .drive import route_scope
            route = self.c.db["drive_routes"].get(route_scope(row, self.c.db["drive_routes"]), {})
            if "name" in export or not route.get("filename_template") and not row.get("original_filename"):
                return
        fid = export.get("file_id")
        if not fid:
            fid = await client.generate_id()
            await self.mark(key, file_id=fid, state="pending")
        row = self.c.db["invoices"].get(key)
        if not row or desired(row, self.c.db["drive_routes"]) != parent:
            self.again = True
            return
        payload = await self.c.hass.async_add_executor_job(read_original, self.c.directory, key, row["document"])
        owner = sha256((self.c.config_entry.entry_id + "/" + key).encode()).hexdigest()
        name = desired_filename(row, self.c.db["drive_routes"])
        destination = await client.resolve_destination(parent, self.reserve_folder) if "/" in parent else parent
        await client.ensure(fid, destination, owner, name, payload)
        await self.mark(key, parent=parent, name=name, state="synced", error="")
        if key in self.c.db["invoices"] and (desired(self.c.db["invoices"][key], self.c.db["drive_routes"]) != parent or desired_filename(self.c.db["invoices"][key], self.c.db["drive_routes"]) != name):
            self.again = True
