import asyncio
import hashlib
import logging
from datetime import timedelta
from pathlib import Path
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .mailbox import fetch
from .parsers import parse_message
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


class BillsCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, _LOGGER, name='Utility Bills', update_interval=timedelta(minutes=15), config_entry=entry)
        self.config = {**entry.data, **entry.options}
        self.store = Store(hass, 1, 'utility_bills.'+entry.entry_id, private=True)
        self.directory = Path(hass.config.path('utility_bills_documents',entry.entry_id))
        self.lock = asyncio.Lock()
        self.db = {'invoices':{}, 'seen':[], 'errors':{}}

    async def _async_setup(self):
        self.db = await self.store.async_load() or self.db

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
                            ingest(self.db['invoices'],record,self.config[record['utility']],name)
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
        return {'invoices': {k:dict(v) for k,v in self.db['invoices'].items()}, 'errors':len(self.db['errors']), 'start_date':self.config['start_date'], 'folder':self.config['folder']}

    async def change(self, key, *, decision=None, amount=None):
        async with self.lock:
            if decision is not None:
                review(self.db['invoices'],key,decision)
            else:
                reimburse(self.db['invoices'],key,amount)
            await self.store.async_save(self.db)
            self.async_set_updated_data(self.snapshot())

    async def retry(self):
        async with self.lock:
            failed=set(self.db['errors'])
            self.db['seen']=[x for x in self.db['seen'] if x not in failed]
            self.db['errors']={}
            await self.store.async_save(self.db)
        await self.async_request_refresh()
