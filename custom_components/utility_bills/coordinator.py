import asyncio
from copy import deepcopy
import hashlib
import logging
from datetime import timedelta, date, datetime, timezone
from pathlib import Path
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .mailbox import fetch, validate
from .parsers import parse_message, extract_contract
from .supplies import migrate_registry, allocate_new, save_supply
from .ledger import ingest
from .registry import migrate_registry_031, get_seen, invoice_identity, add_provenance, public_sources, save_source, save_property, validate_source, all_rows
from .management import migrate_management, apply, event, manual_record
from .sharing import migrate_032, apply_links, validate_links
from .metrics import build_metrics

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

        if 'sources' not in self.db:
            backup = Store(self.hass, 1, 'utility_bills.'+self.config_entry.entry_id+'.pre_031', private=True)
            if await backup.async_load() is None:
                await backup.async_save(deepcopy(self.db))
            updated = migrate_registry_031(self.db, self.config)
            await self.store.async_save(updated)
            self.db = updated

        if self.db.get('sharing_version') != 1:
            backup = Store(self.hass, 1, 'utility_bills.'+self.config_entry.entry_id+'.pre_032', private=True)
            if await backup.async_load() is None:
                await backup.async_save(deepcopy(self.db))
            updated = migrate_032(self.db)
            await self.store.async_save(updated)
            self.db = updated

    async def _async_update_data(self):
        return await self._refresh_sources()

    async def _refresh_sources(self, source_id=None):
        async with self.lock:
            updated=deepcopy(self.db)
            if source_id is not None and source_id not in updated['sources']:
                raise ValueError('Unknown source')
            for sid, source in updated['sources'].items():
                if not source['active'] or (source_id is not None and sid!=source_id):
                    continue
                health=updated['source_health'].setdefault(sid,{})
                health['last_attempt']=datetime.now(timezone.utc).isoformat()
                try:
                    messages = await self.hass.async_add_executor_job(fetch, source, get_seen(updated,sid))
                except Exception:
                    health.update(state='error',message='IMAP connection or fetch failed')
                    continue
                health.update(state='ok',last_success=datetime.now(timezone.utc).isoformat())
                health.pop('message',None)
                for uid, raw in messages:
                    key=sid+':'+uid
                    try:
                        if raw is None:
                            raise ValueError('Message too large')
                        record, pdf = await self.hass.async_add_executor_job(parse_message, raw)
                        record['pdf_sha256']=hashlib.sha256(pdf).hexdigest()
                        identity, existing=invoice_identity(updated,record)
                        if existing is not None:
                            add_provenance(existing,sid,uid)
                        else:
                            name=await self.hass.async_add_executor_job(_write_pdf,self.directory,identity,pdf)
                            allocation=allocate_new(record,updated['supplies'])
                            ingest(updated['invoices'],record,allocation['percent'],name,key=identity)
                            row=updated['invoices'][identity]
                            row.update(allocation,archived=False,revision=0,audit=[],payments=[])
                            add_provenance(row,sid,uid)
                    except Exception:
                        updated['errors'][key]='Invoice requires manual review; unsupported format or conflicting data'
                    updated['seen'].append(key)
            updated['last_sync']=datetime.now(timezone.utc).isoformat()
            try:
                await self.store.async_save(updated)
            except Exception as exc:
                raise UpdateFailed('Invoice storage unavailable') from exc
            self.db=updated
            return self.snapshot()

    async def sync_source(self,source_id=None):
        if source_id is None:
            await self.async_request_refresh()
        else:
            self.async_set_updated_data(await self._refresh_sources(source_id))

    def snapshot(self):
        return {'metrics':build_metrics(self.db,dt_util.now().date()),'last_sync':self.db.get('last_sync'),'invoices': deepcopy(self.db['invoices']), 'errors':len(self.db['errors']), 'start_date':self.db['sources'].get('legacy',{}).get('start_date',self.config.get('start_date','')), 'folder':self.db['sources'].get('legacy',{}).get('folder',self.config.get('folder','')), 'supplies':deepcopy(self.db['supplies']), 'properties':deepcopy(self.db['properties']), 'sources':public_sources(self.db)}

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
            if pdf is not None:
                record['pdf_sha256']=hashlib.sha256(pdf).hexdigest()
            pid=data.get('property_id','')
            if pid:
                if pid not in updated['properties'] or not updated['properties'][pid]['active']:
                    raise ValueError('Unknown or inactive property')
                if allocation.get('supply_id') and allocation.get('property_id') != pid:
                    raise ValueError('Property differs from matched supply')
                allocation['property_id']=pid
            key, existing=invoice_identity(updated,record)
            if existing is not None:
                raise ValueError('Invoice already exists (including removed invoices)')
            name = None
            if pdf is not None:
                name = await self.hass.async_add_executor_job(_write_pdf,self.directory,key,pdf)
            ingest(updated['invoices'],record,allocation['percent'],name,key=key)
            row = updated['invoices'][key]
            row.update(allocation, archived=False, revision=0, audit=[], payments=[])
            event(row,'manual_import',actor)
            await self.store.async_save(updated)
            self.db = updated
            self.async_set_updated_data(self.snapshot())
            return key

    async def save_source(self, values, sid=None):
        async with self.lock:
            updated=deepcopy(self.db)
            source=validate_source(values,updated['sources'].get(sid))
            if source['active']:
                await self.hass.async_add_executor_job(validate,source)
            sid=save_source(updated,source,sid)
            updated['source_health'].pop(sid,None)
            await self.store.async_save(updated)
            self.db=updated
            self.async_set_updated_data(self.snapshot())
            return sid

    async def save_property(self, values, pid=None):
        async with self.lock:
            updated=deepcopy(self.db)
            pid=save_property(updated,values,pid)
            await self.store.async_save(updated)
            self.db=updated
            self.async_set_updated_data(self.snapshot())
            return pid

    async def save_supply(self, values, sid=None):
        async with self.lock:
            updated = deepcopy(self.db)
            sid = save_supply(updated, values, sid)
            pid=updated['supplies'][sid].get('property_id','')
            for key,row in all_rows(updated):
                before=self.db['invoices'].get(key) or self.db['removed'][key]
                if row.get('supply_id')==sid and not row.get('property_id') and pid and values.get('assign_history',False):
                    row['property_id']=pid
                    event(row,'property_assignment',None,{'property_id':pid})
                history_pid=values.get('shared_history_pid')
                if history_pid and row.get('supply_id')==sid and row.get('percent') is not None and row.get('property_id')!=history_pid:
                    links={p:v['percent'] for p,v in row.get('shared_costs',{}).items()}
                    if history_pid not in links:
                        links[history_pid]=updated['supplies'][sid]['shared_properties'][history_pid]
                        apply_links(row,links,updated['properties'])
                        event(row,'shared_property_assignment',None,{'property_id':history_pid})
                if row.get('allocation_revision') != before.get('allocation_revision'):
                    event(row,'rule_allocation',None,{'supply_id':sid})
            await self.store.async_save(updated)
            self.db = updated
            self.async_set_updated_data(self.snapshot())
            return sid

    async def change_allocation(self, key, *, actor=None, **kwargs):
        await self.manage(key, 'allocation', kwargs, actor)

    async def retry(self,source_id=None):
        async with self.lock:
            if source_id is not None and source_id not in self.db['sources']:
                raise ValueError('Unknown source')
            updated=deepcopy(self.db)
            failed={k for k in updated['errors'] if source_id is None or k.startswith(source_id+':')}
            updated['seen']=[x for x in updated['seen'] if x not in failed]
            updated['errors']={k:v for k,v in updated['errors'].items() if k not in failed}
            await self.store.async_save(updated)
            self.db=updated
        await self.sync_source(source_id)
