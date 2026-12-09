import asyncio
from copy import deepcopy
import hashlib
import logging
from datetime import timedelta, date
from pathlib import Path
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .mailbox import fetch
from .parsers import parse_message, extract_contract
from .supplies import migrate_registry, allocate_new, save_supply
from .ledger import ingest, invoice_key
from .management import migrate_management, apply, event, manual_record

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
        if 'removed' not in self.db:
            # Additive schema change: preserve the entire previous Store.
            backup = Store(self.hass, 1, 'utility_bills.'+self.config_entry.entry_id+'.pre_030', private=True)
            if await backup.async_load() is None:
                await backup.async_save(deepcopy(self.db))
            updated = migrate_management(self.db)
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
                        if identity in self.db['removed']:
                            # Removed records act as tombstones and survive retries.
                            if self.db['removed'][identity]['amount_cents'] != record['amount_cents']:
                                raise ValueError('Removed invoice has conflicting amount')
                        elif identity not in self.db['invoices']:
                            name = await self.hass.async_add_executor_job(_write_pdf,self.directory,identity,pdf)
                            allocation = allocate_new(record, self.db['supplies'])
                            ingest(self.db['invoices'], record, allocation['percent'], name)
                            self.db['invoices'][identity].update(allocation, archived=False, revision=0, audit=[], payments=[])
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
        return {'invoices': deepcopy(self.db['invoices']), 'errors':len(self.db['errors']), 'start_date':self.config['start_date'], 'folder':self.config['folder'], 'supplies':deepcopy(self.db['supplies'])}

    async def manage(self, key, operation, data, actor=None, expected=None):
        async with self.lock:
            updated = deepcopy(self.db)
            apply(updated, key, operation, data, actor, expected)
            await self.store.async_save(updated)
            self.db = updated
            self.async_set_updated_data(self.snapshot())

    async def change(self, key, *, decision=None, amount=None, actor=None):
        if decision is not None:
            await self.manage(key, 'review', {'decision':decision}, actor)
        else:
            await self.manage(key, 'payment', {'amount_cents':amount, 'date':date.today().isoformat(),
                              'note':'Legacy set_reimbursement action'}, actor)

    async def add_manual(self, data, pdf=None, actor=None):
        async with self.lock:
            updated = deepcopy(self.db)
            record, allocation = manual_record(data, updated['supplies'])
            key = invoice_key(record)
            if key in updated['invoices'] or key in updated['removed']:
                raise ValueError('Invoice already exists (including removed invoices)')
            name = None
            if pdf is not None:
                name = await self.hass.async_add_executor_job(_write_pdf,self.directory,key,pdf)
            ingest(updated['invoices'],record,allocation['percent'],name)
            row = updated['invoices'][key]
            row.update(allocation, archived=False, revision=0, audit=[], payments=[])
            event(row,'manual_import',actor)
            await self.store.async_save(updated)
            self.db = updated
            self.async_set_updated_data(self.snapshot())
            return key

    async def save_supply(self, values, sid=None):
        async with self.lock:
            updated = deepcopy(self.db)
            sid = save_supply(updated, values, sid)
            for key, row in updated['invoices'].items():
                before = self.db['invoices'][key]
                if row.get('allocation_revision') != before.get('allocation_revision'):
                    event(row,'rule_allocation',None,{'supply_id':sid})
            await self.store.async_save(updated)
            self.db = updated
            self.async_set_updated_data(self.snapshot())
            return sid

    async def change_allocation(self, key, *, actor=None, **kwargs):
        await self.manage(key, 'allocation', kwargs, actor)

    async def retry(self):
        async with self.lock:
            failed=set(self.db['errors'])
            self.db['seen']=[x for x in self.db['seen'] if x not in failed]
            self.db['errors']={}
            await self.store.async_save(self.db)
        await self.async_request_refresh()
