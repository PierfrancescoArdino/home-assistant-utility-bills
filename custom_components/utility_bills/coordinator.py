import asyncio
from copy import deepcopy
import hashlib
import logging
from datetime import timedelta
from pathlib import Path
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .mailbox import fetch
from .parsers import parse_message, extract_contract
from .supplies import migrate_registry, allocate_new, save_supply, change_allocation
from .ledger import ingest, invoice_key, review, reimburse

_LOGGER = logging.getLogger(__name__)


def _write_pdf(directory, key, pdf):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = hashlib.sha256(key.encode()).hexdigest()+'.pdf'
    path = directory / name
    if not path.exists():
        with path.open('xb') as f:
            f.write(pdf)
        path.chmod(0o600)
    return name


def _historical_identities(directory, records):
    result = {}
    for key, row in records.items():
        name = row.get('document')
        expected = hashlib.sha256(key.encode()).hexdigest()+'.pdf'
        if name != expected:
            continue
        try:
            path = directory / name
            if path.stat().st_size <= 15_000_000:
                result[key] = extract_contract(row['provider'], row['utility'], path.read_bytes())
        except OSError:
            pass
    return result


class BillsCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, _LOGGER, name='Utility Bills', update_interval=timedelta(minutes=15), config_entry=entry)
        self.config = {**entry.data, **entry.options}
        self.migration_backup = Store(hass, 1, 'utility_bills.'+entry.entry_id+'.pre_020', private=True)
        self.store = Store(hass, 1, 'utility_bills.'+entry.entry_id, private=True)
        self.directory = Path(hass.config.path('utility_bills_documents',entry.entry_id))
        self.lock = asyncio.Lock()
        self.db = {'invoices':{}, 'seen':[], 'errors':{}}

    async def _async_setup(self):
        self.db = await self.store.async_load() or self.db
        if 'supplies' not in self.db:
            old = deepcopy(self.db)
            identities = await self.hass.async_add_executor_job(
                _historical_identities, self.directory, old['invoices'])
            updated = migrate_registry(old, self.config, identities)
            if old['invoices'] or old['seen'] or old['errors']:
                # Retain original ledger, without touching its PDFs or credentials.
                if await self.migration_backup.async_load() is None:
                    await self.migration_backup.async_save(old)
            await self.store.async_save(updated)
            self.db = updated

    async def _async_update_data(self):
        async with self.lock:
            try:
                messages = await self.hass.async_add_executor_job(fetch, self.config, set(self.db['seen']))
                for key, raw in messages:
                    try:
                        if raw is None:
                            raise ValueError('Message too large')
                        record, pdf = await self.hass.async_add_executor_job(parse_message, raw)
                        identity = invoice_key(record)
                        if identity not in self.db['invoices']:
                            name = await self.hass.async_add_executor_job(_write_pdf,self.directory,identity,pdf)
                            allocation = allocate_new(record, self.db['supplies'])
                            ingest(self.db['invoices'], record, allocation['percent'], name)
                            self.db['invoices'][identity].update(allocation)
                        elif self.db['invoices'][identity]['amount_cents'] != record['amount_cents']:
                            raise ValueError('Duplicate with different amount')
                    except Exception:
                        self.db['errors'][key] = 'Invoice requires manual review; unsupported format or conflicting data'
                    self.db['seen'].append(key)
                await self.store.async_save(self.db)
            except Exception as exc:
                raise UpdateFailed('Invoice mailbox or storage unavailable') from exc
            return self.snapshot()

    def snapshot(self):
        return {'invoices': {k:dict(v) for k,v in self.db['invoices'].items()}, 'errors':len(self.db['errors']), 'start_date':self.config['start_date'], 'folder':self.config['folder'], 'supplies':deepcopy(self.db['supplies'])}

    async def change(self, key, *, decision=None, amount=None):
        async with self.lock:
            if decision is not None:
                review(self.db['invoices'],key,decision)
            else:
                reimburse(self.db['invoices'],key,amount)
            await self.store.async_save(self.db)
            self.async_set_updated_data(self.snapshot())

    async def save_supply(self, values, sid=None):
        async with self.lock:
            updated = deepcopy(self.db)
            sid = save_supply(updated, values, sid)
            await self.store.async_save(updated)
            self.db = updated
            self.async_set_updated_data(self.snapshot())
            return sid

    async def change_allocation(self, key, **kwargs):
        async with self.lock:
            updated = deepcopy(self.db)
            change_allocation(updated, key, **kwargs)
            await self.store.async_save(updated)
            self.db = updated
            self.async_set_updated_data(self.snapshot())

    async def retry(self):
        async with self.lock:
            failed=set(self.db['errors'])
            self.db['seen']=[x for x in self.db['seen'] if x not in failed]
            self.db['errors']={}
            await self.store.async_save(self.db)
        await self.async_request_refresh()
