import asyncio
from copy import deepcopy
import hashlib
import logging
import os
import tempfile
from functools import partial
from . import intake, portals
from .providers import is_windtre, is_native, defer_bulk_check
from .exporter import Exporter, drive_entry, read_original
from .drive import DriveClient, historical_candidates
from .allocations import validate_rule
from datetime import timedelta, date, datetime, timezone
from pathlib import Path
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .mailbox import validate
from .parsers import extract_contract
from .bands import extract_bands
from .consumption import enrich
from .supplies import migrate_registry, save_supply
from .registry import migrate_registry_031, migrate_billing, get_seen, add_provenance, public_sources, save_source, save_property, validate_source, all_rows
from .management import migrate_management, apply, event, manual_record
from .sharing import migrate_032, apply_links, validate_links
from .metrics import build_metrics

_LOGGER = logging.getLogger(__name__)


def _write_pdf(directory, key, pdf):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = hashlib.sha256(key.encode()).hexdigest()+'.pdf'
    path = directory / name
    if path.exists():
        if path.is_symlink() or path.read_bytes() != pdf:
            raise ValueError("Archived original differs from incoming PDF")
        return name
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(pdf)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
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
        self.sync_lock = asyncio.Lock()
        self.portal_clients = {}
        self.inbox = Path(hass.config.path('utility_bills_inbox', entry.entry_id))
        self.exporter = Exporter(self)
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

        if self.db.get("billing_version") != 4:
            backup = Store(self.hass, 1, "utility_bills."+self.config_entry.entry_id+".pre_040", private=True)
            if await backup.async_load() is None:
                await backup.async_save(deepcopy(self.db))
            updated = deepcopy(self.db)
            migrate_billing(updated)
            await self.store.async_save(updated)
            self.db = updated

        if self.config.get("first_home") and not self.db.get("first_home_created"):
            updated = deepcopy(self.db)
            if not updated["properties"]:
                save_property(updated, {"name": self.config["first_home"], "active": True})
            updated["first_home_created"] = True
            await self.store.async_save(updated)
            self.db = updated

        if not self.db.get("bands_backfilled_v1"):
            updated = deepcopy(self.db)
            await self.hass.async_add_executor_job(self._backfill_bands, updated["invoices"])
            updated["bands_backfilled_v1"] = True
            await self.store.async_save(updated)
            self.db = updated

        if not self.db.get("usage_backfilled_v1"):
            updated = deepcopy(self.db)
            await self.hass.async_add_executor_job(self._backfill_usage, updated["invoices"])
            updated["usage_backfilled_v1"] = True
            await self.store.async_save(updated)
            self.db = updated

        # Old versions only stored auth_required. Recover what can be known offline.
        from .providers import previous_wind_failure
        for sid, health in self.db.get("source_health", {}).items():
            if (is_windtre(sid) and sid in self.db["sources"]
                    and health.get("state") == "auth_required" and not health.get("auth_reason")):
                try:
                    health["auth_reason"] = previous_wind_failure(await self.windtre_store(sid).async_load())
                except Exception:
                    health["auth_reason"] = "stage_unknown"

    def _backfill_usage(self, invoices):
        for key, row in invoices.items():
            if (row.get("provider") not in {"aqp", "edison"} or not row.get("document")
                    or row.get("consumption") not in (None, "")):
                continue
            try:
                pdf = read_original(self.directory, key, row["document"])
            except (ValueError, OSError):
                continue
            if row.get("pdf_sha256") and hashlib.sha256(pdf).hexdigest() != row["pdf_sha256"]:
                continue
            enrich(row, pdf)

    def _backfill_bands(self, invoices):
        for key, row in invoices.items():
            if (row.get("provider") != "windtre" or row.get("utility") != "electricity"
                    or not row.get("document") or row.get("monthly_bands_kwh")):
                continue
            try:
                pdf = read_original(self.directory, key, row["document"])
            except (ValueError, OSError):
                continue
            if bands := extract_bands(pdf, row):
                row["monthly_bands_kwh"] = bands

    async def commit(self, updated):
        await self.store.async_save(updated)
        self.db = updated
        self.async_set_updated_data(self.snapshot())

    async def configure_inbox(self, active, portal=False):
        await self.hass.async_add_executor_job(partial(self.inbox.mkdir, mode=0o700, parents=True, exist_ok=True))
        async with self.lock:
            updated = deepcopy(self.db)
            updated["sources"]["folder"] = {"kind":"folder", "active":active, "name":"PDF inbox"}
            updated["sources"]["myaqp"] = {"kind":"myaqp","active":portal,"name":"MyAQP"}
            await self.commit(updated)

    @property
    def aqp_directory(self):
        return self.inbox / "aqp_http"

    async def aqp_connection(self):
        from . import aqp_manager as manager
        def read():
            folder = self.aqp_directory
            if folder.is_symlink():
                raise ValueError("Invalid directory")
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not (folder / "connection.json").exists():
                return "waiting_worker", []
            return manager.status(folder)
        return await self.hass.async_add_executor_job(read)

    async def configure_aqp_http(self, selected):
        from . import aqp_manager as manager
        sid = "aqp_http"
        async with self.sync_lock, self.lock:
            state, remote = await self.aqp_connection()
            matches = manager.choices(self.db, remote)
            if selected and (state in ("stale", "auth_required", "error")
                             or not set(selected) <= matches.keys()):
                raise ValueError("Check available supplies")
            pairs = {k: matches[k] for k in selected}
            await self.hass.async_add_executor_job(manager.configure, self.aqp_directory,
                                                   list(pairs.values()), True)
            updated = deepcopy(self.db)
            updated["sources"][sid] = dict(kind=sid, provider="aqp", name="MyAQP HTTP",
                                           active=bool(selected), links=pairs)
            updated["source_health"][sid] = {"state": "waiting_worker" if selected else "paused"}
            await self.commit(updated)
            self._aqp_notice(sid, False)

    async def _poll_aqp_http(self, sid, source):
        from . import aqp_manager as manager
        from .parsers import parse_pdf
        state, remote = await self.aqp_connection()
        links = source["links"]
        if not links or manager.choices(self.db, list(links.values())) != links:
            await self.hass.async_add_executor_job(manager.configure, self.aqp_directory, [])
            raise ValueError("Local contracts changed")
        if state in ("ok", "syncing", "waiting_selection") and not set(links.values()) <= set(remote):
            raise ValueError("Remote contracts changed")
        files, invalid = await self.hass.async_add_executor_job(
            manager.invoice_files, self.aqp_directory, get_seen(self.db, sid), set(links.values()))
        for uid, key, pdf in files:
            try:
                record = await self.hass.async_add_executor_job(parse_pdf, pdf)
                if (record.get("provider") != "aqp" or record.get("utility") != "water"
                        or manager.fingerprint(record["contract_id"]) != key):
                    raise ValueError("Mismatched AQP PDF")
            except (ValueError, KeyError, TypeError):
                invalid = True
                continue
            await self._receive(sid, source, uid, record, pdf)
        return "error" if invalid and state != "auth_required" else state

    async def _async_update_data(self):
        return await self._refresh_sources(scheduled=True)

    def _due(self, sid, source):
        """Use the persisted attempt time so a reload cannot reset the daily interval."""
        if source.get("kind") != "portal" or not (
                is_windtre(sid) or is_native(sid) or
                (source.get("provider") == "edison" and "selected" in source)):
            return True
        health = self.db["source_health"].get(sid, {})
        if health.get("state") == "auth_required":
            return False
        try:
            last = datetime.fromisoformat(health.get("last_attempt"))
            elapsed = datetime.now(timezone.utc) - last
        except (ValueError, TypeError, OverflowError):
            return True
        return elapsed < timedelta(0) or elapsed >= timedelta(days=1)

    async def _maintain_aqp(self, sid):
        """Keep opted-in sessions alive independently of ledger scans."""
        from .aqp_native import authorize
        try:
            secret = await self.aqp_native_store(sid).async_load()
            if not secret or not secret.get("maintain"):
                return
            async with asyncio.timeout(80):
                grant = await authorize(secret)
                await grant.session.close()
        except portals.ReauthenticationRequired:
            state = "auth_required"
        except Exception:
            state = "error"
        else:
            state = "ok"
        async with self.lock:
            updated = deepcopy(self.db)
            health = updated["source_health"][sid]
            health.update(session_state=state, session_checked=datetime.now(timezone.utc).isoformat())
            if state == "auth_required":
                health.update(state=state, auth_notice=True)
            await self.commit(updated)
        if state == "auth_required":
            self.connection_issue(sid, True)
            self._aqp_notice(sid, True)

    async def _refresh_sources(self, source_id=None, *, scheduled=False):
        async with self.sync_lock:
            if source_id is not None and source_id not in self.db["sources"]:
                raise ValueError("Unknown source")
            sources = list(self.db["sources"].items())
            if scheduled:
                await asyncio.gather(*(self._maintain_aqp(sid) for sid, source in sources
                    if source["active"] and is_native(sid) and source.get("provider") == "aqp"
                    and not self._due(sid, source)
                    and self.db["source_health"][sid].get("state") != "auth_required"))
            await asyncio.gather(*(self.poll(sid, source) for sid, source in sources
                if source["active"] and source_id in (None, sid)
                and ((not scheduled and (source_id is not None or not defer_bulk_check(
                    sid, self.db["source_health"].get(sid, {})))) or self._due(sid, source))))
            async with self.lock:
                updated = deepcopy(self.db)
                if updated.get("forecast_meters"):
                    from .forecast import forecasts
                    forecasts(updated, self.hass, dt_util.now(), capture=True)
                updated["last_sync"] = datetime.now(timezone.utc).isoformat()
                await self.commit(updated)
            self.exporter.schedule()
            return self.snapshot()

    async def bind_portal(self, sid, name, client: portals.Portal):
        """Bind an authenticated client using a stable account-specific entry ID."""
        if not sid or ":" in sid:
            raise ValueError("Invalid portal account ID")
        source = dict(kind="portal", provider=client.provider, name=name, active=True)
        async with self.sync_lock, self.lock:
            previous = self.db["sources"].get(sid)
            if previous and (previous.get("kind") != "portal"
                             or previous.get("provider") != client.provider):
                raise ValueError("Source ID already in use")
            updated = deepcopy(self.db)
            if client.provider == "aqp":
                # Binding alone cannot enable polling or restore an unverified selection.
                source["active"] = False
                client.selected = frozenset()
                client.confirmed_history = frozenset()
                if previous and "selected" in previous:
                    # Suggestions only. Revalidate each selection against fresh discovery.
                    source["selected"] = list(previous["selected"])
            updated["sources"][sid] = source
            if client.provider != "aqp":
                updated["source_health"].pop(sid, None)
            await self.commit(updated)
            old = self.portal_clients.get(sid)
            self.portal_clients[sid] = client
            if old is not None and old is not client and client.provider == "aqp":
                await old.access.close()

    async def select_aqp(self, sid, client, choices, selected, history):
        from .aqp_setup import selected_contracts

        async with self.sync_lock, self.lock:
            source = self.db["sources"].get(sid, {})
            if (source.get("provider") != "aqp" or source.get("kind") != "portal"
                    or self.portal_clients.get(sid) is not client or client is None):
                raise ValueError("Account changed")
            contracts = (selected_contracts(self.db, choices, selected, history)
                         if selected else frozenset())
            updated = deepcopy(self.db)
            updated["sources"][sid].update(active=bool(contracts), selected=list(selected))
            health = updated["source_health"].setdefault(sid, {})
            expired = health.get("state") == "auth_required"
            health["state"] = "not_checked"
            health.pop("auth_notice", None)
            await self.commit(updated)
            client.selected = contracts
            client.confirmed_history = frozenset(choices[k].contract for k in selected
                                                 if choices[k].active is not True)
            if expired:
                self._aqp_notice(sid, False)

    def _aqp_notice(self, sid, expired):
        from homeassistant.components import persistent_notification
        key = hashlib.sha256(f"{self.config_entry.entry_id}:{sid}".encode()).hexdigest()
        notice = "utility_bills_aqp_" + key
        if expired:
            persistent_notification.async_create(
                self.hass, "Sincronizzazione MyAQP sospesa. Per riprendere occorre "
                "autorizzare nuovamente il collegamento e confermare le forniture. "
                "Le fatture già importate restano disponibili.",
                title="MyAQP · Accesso richiesto", notification_id=notice)
        else:
            persistent_notification.async_dismiss(self.hass, notice)

    async def close_aqp_clients(self):
        async with self.sync_lock:
            for sid, client in list(self.portal_clients.items()):
                if client.provider == "aqp":
                    self.portal_clients.pop(sid)
                    await client.access.close()

    def windtre_store(self, sid="windtre_native"):
        return Store(self.hass, 1, "utility_bills." + self.config_entry.entry_id + "." + sid, private=True)

    async def configure_windtre(self, token, pairs=(), mappings=None, *, authorization=None, refresh_token=None,
                                sid="windtre_native", name="WINDTRE Luce e Gas"):
        from .windtre_portal import link_points, client_authorization

        async with self.sync_lock, self.lock:
            updated = deepcopy(self.db)
            if not is_windtre(sid) or updated["sources"].get(sid, {}).get("provider", "windtre") != "windtre":
                raise ValueError("Invalid profile")
            store = self.windtre_store(sid)
            previous = await store.async_load()
            if token is None:
                updated["sources"].pop(sid, None)
                updated["source_health"].pop(sid, None)
                await store.async_remove()
            else:
                selected = link_points(updated, pairs, mappings or {})
                for other, account in updated["sources"].items():
                    if other != sid and is_windtre(other) and set(selected).intersection(account["selected"]):
                        raise ValueError("Supply already assigned")
                secret = dict(token=token, authorization=client_authorization(authorization),
                              points=[list(p) for p in pairs])
                if refresh_token:
                    secret["oauth"] = {"refresh_token": refresh_token}
                updated["sources"][sid] = dict(kind="portal", provider="windtre",
                    name=name, active=True, selected=list(selected))
                updated["source_health"][sid] = dict(state="not_checked")
                await store.async_save(secret)
            try:
                await self.commit(updated)
            except Exception:
                if previous is None:
                    await store.async_remove()
                else:
                    await store.async_save(previous)
                raise
            self.connection_issue(sid, False)
        if token is not None:
            self.hass.async_create_task(self.sync_source(sid))

    def aqp_native_store(self, sid="aqp_native"):
        return Store(self.hass, 1, "utility_bills." + self.config_entry.entry_id + "." + sid, private=True)

    async def configure_native(self, secret, choices=None, selected=(), history=False, *, sid="aqp_native", name="MyAQP HTTP"):
        from .providers import is_native
        if not is_native(sid):
            raise ValueError("Invalid source")
        from .aqp_setup import selected_contracts

        async with self.sync_lock, self.lock:
            updated = deepcopy(self.db)
            store = self.aqp_native_store(sid)
            previous = await store.async_load()
            if secret is None:
                updated["sources"].pop(sid, None)
                updated["source_health"].pop(sid, None)
                await store.async_remove()
            else:
                contracts = selected_contracts(self.db, choices, selected, history)
                if any(k != sid and is_native(k) and set(item.get("selected", [])) & set(selected)
                       for k, item in updated["sources"].items()):
                    raise ValueError("Supply already connected")
                secret = dict(secret, contracts=sorted(contracts))
                updated["sources"][sid] = dict(kind="portal", provider="aqp",
                    name=name, active=True, selected=list(selected))
                health = updated["source_health"].setdefault(sid, {})
                health.update(state="not_checked", auth_notice=False)
                await store.async_save(secret)
            try:
                await self.commit(updated)
            except Exception:
                if previous is None:
                    await store.async_remove()
                else:
                    await store.async_save(previous)
                raise
            self._aqp_notice(sid, False)
            self.connection_issue(sid, False)

    async def _poll_native(self, source, stats=None, *, sid="aqp_native"):
        from .aqp_native import client, last_year, known_invoice_dates
        from .supplies import find_supply

        store = self.aqp_native_store(sid)
        secret = await store.async_load()
        if not secret or not secret.get("session"):
            return "auth_required"
        contracts = secret["contracts"]
        linked = {find_supply(self.db["supplies"], dict(provider="aqp", utility="water",
                                                       contract_id=k)) for k in contracts}
        if not contracts or None in linked or linked != set(source["selected"]):
            raise ValueError("MyAQP supply changed")
        cutoff = last_year(dt_util.now().date())
        portal = client(secret, contracts, issued_since=cutoff,
                        known_issued=known_invoice_dates(all_rows(self.db)))
        try:
            async with portal.access, asyncio.timeout(120):
                async for uid, record, pdf in portals.pull(
                        portal, get_seen(self.db, sid), isolate_invalid=True, stats=stats):
                    if record is not None and date.fromisoformat(record["issued"]) < cutoff:
                        if stats is not None:
                            stats["outside_window_after_pdf"] = stats.get("outside_window_after_pdf", 0) + 1
                        continue
                    await self._receive(sid, source, uid, record, pdf)
        except portals.ReauthenticationRequired:
            await store.async_save({k: secret[k] for k in ("accounts", "classes")})
            return "auth_required"
        finally:
            if stats is not None:
                stats.update(portal.schema.history_stats, issued_since=cutoff.isoformat())
        return "ok"

    def edison_store(self, sid):
        return Store(self.hass, 1, "utility_bills." + self.config_entry.entry_id + "." + sid, private=True)

    async def configure_edison(self, sid, source, secret, mappings):
        from .supplies import find_supply

        async with self.sync_lock, self.lock:
            updated = deepcopy(self.db)
            old = updated["sources"].get(sid)
            if old and old.get("provider") != "edison":
                raise ValueError("wrong provider")
            store = self.edison_store(sid)
            if source is None:
                await store.async_remove()
                self._edison_notice(sid, False)
                updated["sources"].pop(sid, None)
            else:
                for item in source["selected"]:
                    point = item["point"]
                    if any(s.get("provider") == "edison" and other != sid and
                           any(x["point"] == point for x in s["selected"])
                           for other, s in updated["sources"].items()):
                        raise ValueError("already connected")
                    values = dict(provider="edison", utility=item["utility"], contract_id=point,
                                  name=item["label"].split(" · " + item["code"])[0], active=True)
                    if not find_supply(updated["supplies"], values):
                        values.update(mappings[item["code"]])
                        save_supply(updated, values)
                updated["sources"][sid] = source
                if secret is not None:
                    await store.async_save(secret)
            updated["source_health"].pop(sid, None)
            await self.commit(updated)
            self.connection_issue(sid, False)
            if source:
                self._edison_notice(sid, False)
        if source:
            self.hass.async_create_task(self.sync_source(sid))

    def _edison_notice(self, sid, expired):
        from homeassistant.components import persistent_notification
        notice = "utility_bills_" + sid
        if expired:
            persistent_notification.async_create(
                self.hass, "Utility Bills → Edison · Account e forniture → "
                + self.db["sources"][sid]["name"] + ". Aggiorna l’accesso per riprendere la sincronizzazione.",
                title="Edison · Accesso richiesto", notification_id=notice)
        else:
            persistent_notification.async_dismiss(self.hass, notice)

    async def _edison_client(self, sid, source):
        from .edison_portal import Edison
        from .supplies import find_supply

        store = self.edison_store(sid)
        secret = await store.async_load()
        if not secret or not secret.get("token"):
            return None
        selected = [item for item in source["selected"] if find_supply(self.db["supplies"], {
            "provider": "edison", "utility": item["utility"], "contract_id": item["point"]})]
        return Edison(secret, selected, source["start"], store.async_save)

    async def set_source_active(self, sid, active):
        async with self.sync_lock, self.lock:
            updated = deepcopy(self.db)
            if updated["sources"][sid].get("kind", "imap") not in ("portal", "imap"):
                raise ValueError("Unsupported source")
            updated["sources"][sid]["active"] = active
            updated["source_health"].setdefault(sid, {})["state"] = "not_checked" if active else "paused"
            await self.commit(updated)
            if not active:
                self.connection_issue(sid, False)

    def connection_issue(self, sid, expired):
        try:
            from homeassistant.helpers import issue_registry as ir
        except ImportError:
            return
        issue = "auth_" + hashlib.sha256(f"{self.config_entry.entry_id}:{sid}".encode()).hexdigest()
        if expired:
            ir.async_create_issue(self.hass, "utility_bills", issue, is_fixable=False,
                severity=ir.IssueSeverity.WARNING, translation_key="reauthorize",
                translation_placeholders={"name": self.db["sources"][sid]["name"]})
        else:
            ir.async_delete_issue(self.hass, "utility_bills", issue)

    async def poll(self, sid, source):
        now = datetime.now(timezone.utc).isoformat()
        from .providers import adapter, is_native
        result = await adapter(sid, source)(self, sid, source)
        state, auth_reason = result.state, result.auth_reason
        sync_reason, scan_stats = result.sync_reason, result.stats
        async with self.lock:
            if self.db["sources"].get(sid) != source:
                return
            updated = deepcopy(self.db)
            health = updated["source_health"].setdefault(sid, {})
            if (source.get("provider") == "edison" and "selected" in source
                    and state == "auth_required" and health.get("state") != state):
                self._edison_notice(sid, True)
            is_aqp = source.get("kind") in {"aqp_http", "portal"} and source.get("provider") == "aqp"
            notice = health.get("auth_notice", health.get("state") == "auth_required")
            aqp_expired = is_aqp and state == "auth_required" and not notice
            aqp_recovered = is_aqp and state == "ok" and notice
            if aqp_expired or aqp_recovered:
                health["auth_notice"] = aqp_expired
            if source.get("provider") == "edison" and "selected" in source:
                if is_native(sid):
                    health.pop("session_state", None)
                    health.pop("session_checked", None)
                if scan_stats:
                    health["last_scan"] = scan_stats
                else:
                    health.pop("last_scan", None)
                if state == "error":
                    health["sync_reason"] = sync_reason
                else:
                    health.pop("sync_reason", None)
                if state == "auth_required":
                    if auth_reason or "auth_reason" not in health:
                        health.update(auth_reason=auth_reason or "credentials_missing",
                                      auth_detected_at=now)
                elif state == "ok":
                    health.pop("auth_reason", None)
                    health.pop("auth_detected_at", None)
            if (is_native(sid) and source.get("provider") == "aqp") or is_windtre(sid):
                if is_native(sid):
                    health.pop("session_state", None)
                    health.pop("session_checked", None)
                if scan_stats:
                    health["last_scan"] = scan_stats
                else:
                    health.pop("last_scan", None)
                if state == "error":
                    health["sync_reason"] = sync_reason
                else:
                    health.pop("sync_reason", None)
            if is_windtre(sid):
                if state == "auth_required":
                    health["auth_reason"] = auth_reason or "stage_unknown"
                else:
                    health.pop("auth_reason", None)
            health.update(state=state, last_attempt=now)
            if state == "ok":
                health["last_success"] = datetime.now(timezone.utc).isoformat()
                if result.last_renewal:
                    health["last_renewal"] = result.last_renewal
            await self.commit(updated)
            if source.get("kind") == "portal" and state in ("ok", "auth_required"):
                self.connection_issue(sid, state == "auth_required")
            if aqp_expired or aqp_recovered:
                self._aqp_notice(sid, aqp_expired)

    async def _receive(self, sid, source, uid, record, pdf):
        ref = sid + ":" + uid
        async with self.lock:
            if self.db["sources"].get(sid) != source or ref in self.db["seen"]:
                return
            updated = deepcopy(self.db)
            try:
                if record is None:
                    raise ValueError("Unreadable document")
                await self.hass.async_add_executor_job(intake.reconcile, updated, record, pdf, sid, uid,
                                                       partial(_write_pdf, self.directory))
            except (ValueError, KeyError):
                updated = deepcopy(self.db)
                updated["errors"][ref] = "Review the original or correct the source and retry"
                if pdf:
                    name = await self.hass.async_add_executor_job(_write_pdf, self.directory, "candidate/"+ref, pdf)
                    updated["candidates"][ref] = name
            else:
                updated["errors"].pop(ref, None)
                updated["candidates"].pop(ref, None)
            updated["seen"].append(ref)
            await self.commit(updated)

    async def sync_source(self,source_id=None):
        if source_id in (None, "aqp_http"):
            from . import aqp_manager as manager
            async with self.sync_lock:
                source = self.db["sources"].get("aqp_http", {})
                if source.get("active"):
                    await self.hass.async_add_executor_job(
                        manager.configure, self.aqp_directory, list(source["links"].values()), True)
        # A targeted check bypasses the interval. Bulk checks respect WINDTRE protection.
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

        self.exporter.schedule()

    async def change(self, key, *, decision=None, amount=None, actor=None):
        if decision is not None:
            await self.manage(key, 'review', {'decision':decision}, actor)
        else:
            await self.manage(key, 'payment', {'amount_cents':amount, 'date':date.today().isoformat(),
                              'note':'Legacy set_reimbursement action'}, actor)

    async def add_manual(self, data, pdf=None, actor=None, candidate=None, original_name=None):
        async with self.lock:
            updated = deepcopy(self.db)
            record, allocation = manual_record(data, updated["supplies"])
            pid = data.get("property_id")
            if pid:
                if not updated["properties"].get(pid, {}).get("active"):
                    raise ValueError("Unknown or inactive property")
                if (allocation.get("supply_id") and allocation.get("property_id") != pid and
                        pid not in allocation.get("allocations", {}) and pid not in allocation.get("shared_costs", {})):
                    raise ValueError("Property differs from matched supply")
                if not allocation.get("supply_id"):
                    allocation["property_id"] = pid
            if candidate:
                pdf = await self.hass.async_add_executor_job(read_original, self.directory, "candidate/"+candidate,
                                                            updated["candidates"][candidate])
            from .drive import original_filename
            if pdf and original_filename(original_name):
                record["original_filename"] = original_filename(original_name)
            key = await self.hass.async_add_executor_job(partial(intake.reconcile, updated, record, pdf,
                "manual", record["number"], partial(_write_pdf,self.directory), allocation=allocation, actor=actor))
            if candidate:
                sid, uid = candidate.split(":",1)
                add_provenance(updated["invoices"][key],sid,uid)
                updated["errors"].pop(candidate, None)
                updated["candidates"].pop(candidate)
            await self.commit(updated)
        self.exporter.schedule()
        return key

    async def attach_original(self, key, revision, pdf, actor, original_name=None):
        from .parsers import parse_pdf, ParseError
        try:
            extracted = await self.hass.async_add_executor_job(parse_pdf, pdf)
        except ParseError:
            extracted = None
        async with self.lock:
            updated = deepcopy(self.db)
            row = updated["invoices"][key]
            if row.get("document") or row.get("revision", 0) != revision:
                raise ValueError("The invoice changed or already has an original")
            if extracted:
                from .supplies import normalize_contract
                old_id = normalize_contract(row.get("contract_id"))
                new_id = normalize_contract(extracted.get("contract_id"))
                if old_id and new_id and old_id != new_id:
                    raise ValueError("The PDF belongs to another contract")
                fields = ("provider", "utility", "amount_cents", "issued", "due", "period_start", "period_end")
                same_number = (row["number"] == extracted["number"] or (row["provider"] == "aqp" and
                               row["number"].lstrip("0") == extracted["number"].lstrip("0")))
                same_due = row.get("due_cents", row["amount_cents"]) == extracted.get("due_cents", extracted["amount_cents"])
                if any(row[k] != extracted[k] for k in fields) or not same_number or not same_due:
                    raise ValueError("The PDF does not match this invoice")
                if new_id and not old_id:
                    row["contract_id"] = new_id
            await self.hass.async_add_executor_job(enrich, row, pdf)
            row["document"] = await self.hass.async_add_executor_job(_write_pdf, self.directory, key, pdf)
            row["pdf_sha256"] = hashlib.sha256(pdf).hexdigest()
            from .drive import original_filename
            if original_filename(original_name):
                row["original_filename"] = original_filename(original_name)
            event(row,"attach_original",actor)
            await self.commit(updated)
        self.exporter.schedule()

    async def set_rule(self, sid, data, expected):
        async with self.lock:
            updated = deepcopy(self.db)
            supply = updated["supplies"][sid]
            rules = supply.setdefault("rules", [])
            if len(rules) != expected:
                raise ValueError("Rules changed; refresh the card")
            rule = validate_rule(data, updated["properties"])
            rule["revision"] = len(rules) + 1
            rules.append(rule)
            await self.commit(updated)

    async def enable_invoice_export(self, key):
        from .drive import desired
        if not drive_entry(self.hass):
            raise ValueError("Connect Google Drive first")
        async with self.lock:
            row = self.db["invoices"].get(key)
            if not row or not row.get("document"):
                raise ValueError("Original PDF unavailable")
            if not desired({**row, "export_enabled": True}, self.db.get("drive_routes", {})):
                raise ValueError("No eligible Drive destination configured")
            updated = deepcopy(self.db)
            updated["invoices"][key]["export_enabled"] = True
            await self.commit(updated)
        self.exporter.schedule()

    async def configure_drive(self, scope, new, paid, criterion, history, path_template=None, filename_template=None):
        from .drive import valid_scope, validate_path_template, validate_filename_template
        entry = drive_entry(self.hass)
        if entry is None:
            raise ValueError("Connect Google Drive in Add integration first")
        if not valid_scope(self.db, scope):
            raise ValueError("Unknown supply")
        property_archive = criterion.startswith("property:") and criterion[9:] in self.db["properties"] and scope != "*"
        if not property_archive and criterion not in ("supplier","reimbursed"):
            raise ValueError("Unknown routing criterion")
        route = None
        if new or paid:
            if new == paid:
                raise ValueError("Choose two different folders")
            client = DriveClient(entry.runtime_data)
            for fid in (new, paid):
                await client.check_folder(fid)
            route = {"new":new, "paid":paid, "criterion":criterion}
            if path_template is not None:
                route["path_template"] = validate_path_template(path_template)
            if filename_template is not None:
                route["filename_template"] = validate_filename_template(filename_template)
        async with self.lock:
            updated = deepcopy(self.db)
            if route:
                if path_template is None and "path_template" in updated["drive_routes"].get(scope, {}):
                    route["path_template"] = updated["drive_routes"][scope]["path_template"]
                if filename_template is None and "filename_template" in updated["drive_routes"].get(scope, {}):
                    route["filename_template"] = updated["drive_routes"][scope]["filename_template"]
                updated["drive_routes"][scope] = route
                if history:
                    for row in historical_candidates(updated, scope):
                        row["export_enabled"] = True
            else:
                updated["drive_routes"].pop(scope, None)
            await self.commit(updated)
        self.exporter.schedule()

    async def save_source(self, values, sid=None):
        previous = self.db["sources"].get(sid)
        source = validate_source(values, previous)
        if source["active"]:
            await self.hass.async_add_executor_job(validate, source)
        async with self.lock:
            if self.db["sources"].get(sid) != previous:
                raise ValueError("Source changed during validation")
            updated = deepcopy(self.db)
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
                if 'allocations' not in row and row.get('supply_id')==sid and not row.get('property_id') and pid and values.get('assign_history',False):
                    row['property_id']=pid
                    event(row,'property_assignment',None,{'property_id':pid})
                history_pid=values.get('shared_history_pid')
                if history_pid and 'allocations' not in row and row.get('supply_id')==sid and row.get('percent') is not None and row.get('property_id')!=history_pid:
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
            await self.store.async_save(updated)
            self.db=updated
        await self.sync_source(source_id)
