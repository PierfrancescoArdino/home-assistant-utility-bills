import voluptuous as vol
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from datetime import date
from .management import money
from homeassistant.const import Platform
from homeassistant.components.http import StaticPathConfig
from . import api
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service import async_register_admin_service
from .coordinator import BillsCoordinator

DOMAIN = 'utility_bills'
PLATFORMS = [Platform.SENSOR,Platform.BINARY_SENSOR,Platform.BUTTON]

async def async_setup(hass, config):
    api.register(hass)
    await hass.http.async_register_static_paths([StaticPathConfig(
        '/utility_bills_static/utility-bills-card.js',
        str(Path(__file__).parent / 'frontend' / 'utility-bills-card.js'), False),
        StaticPathConfig('/utility_bills_static/utility-cards.js',
                         str(Path(__file__).parent / 'frontend' / 'utility-cards.js'), False),
        StaticPathConfig('/utility_bills_static/utility-collections.js',
                         str(Path(__file__).parent / 'frontend' / 'utility-collections.js'), False),
        StaticPathConfig('/utility_bills_static/drive-picker.html',
                         str(Path(__file__).parent / 'frontend' / 'drive-picker.html'), False)])
    return True


async def async_setup_entry(hass, entry):
    if entry.data.get("kind") == "drive":
        from homeassistant.helpers import config_entry_oauth2_flow as oauth
        from .application_credentials import DriveSession
        implementation = await oauth.async_get_config_entry_implementation(hass, entry)
        entry.runtime_data = DriveSession(hass, entry, implementation)
        for ledger in hass.config_entries.async_entries(DOMAIN):
            runtime = getattr(ledger, "runtime_data", None)
            if isinstance(runtime, BillsCoordinator):
                runtime.exporter.schedule()
        return True
    coordinator = BillsCoordinator(hass,entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry,PLATFORMS)

    from homeassistant.core import SupportsResponse
    from .metrics import statement

    async def get_statement(call):
        try:
            return statement(coordinator.db, call.data["property_id"], call.data.get("month"))
        except ValueError as exc:
            raise HomeAssistantError(str(exc)) from exc

    async_register_admin_service(hass, DOMAIN, "get_statement", get_statement,
        schema=vol.Schema({vol.Required("property_id"): str,
                           vol.Optional("month"): vol.Match(r"^\d{4}-(0[1-9]|1[0-2])$")}), supports_response=SupportsResponse.ONLY)

    async def review_bill(call):
        try:
            await coordinator.change(call.data['invoice'],decision=call.data['decision'],actor=call.context.user_id)
        except (KeyError,ValueError) as exc:
            raise HomeAssistantError('Invalid invoice or status') from exc

    async def set_reimbursement(call):
        try:
            amount=int((Decimal(str(call.data['amount']))*100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
            data = {"amount_cents": amount, "date": call.data.get("date", date.today().isoformat()),
                    "note": call.data.get("note", "Set reimbursement")}
            if "property_id" in call.data:
                data["property_id"] = call.data["property_id"]
            await coordinator.manage(call.data["invoice"], "payment", data, call.context.user_id)
        except (KeyError,ValueError,ArithmeticError) as exc:
            raise HomeAssistantError('Invalid invoice or reimbursement') from exc

    async def assign_supply(call):
        try:
            await coordinator.change_allocation(call.data['invoice'], supply_id=call.data['supply_id'],
                                                apply_rule=call.data['apply_rule'],actor=call.context.user_id)
        except (KeyError, ValueError) as exc:
            raise HomeAssistantError('Invalid supply assignment or invoice status') from exc

    async def set_invoice_share(call):
        try:
            await coordinator.change_allocation(call.data['invoice'], percent=call.data['percent'],actor=call.context.user_id)
        except (KeyError, ValueError) as exc:
            raise HomeAssistantError('Invalid invoice share or status') from exc

    async def sync(call):
        try:
            await coordinator.sync_source(call.data.get('source_id'))
        except ValueError as exc:
            raise HomeAssistantError('Unknown import source') from exc

    async def retry(call):
        try:
            await coordinator.retry(call.data.get('source_id'))
        except ValueError as exc:
            raise HomeAssistantError('Unknown import source') from exc

    def lifecycle(operation):
        async def handler(call):
            try:
                data={'confirm':call.data['confirm']} if operation=='remove' else {}
                await coordinator.manage(call.data['invoice'],operation,data,call.context.user_id)
            except (ValueError,KeyError) as exc:
                raise HomeAssistantError('Invalid invoice, state or confirmation') from exc
        return handler

    async_register_admin_service(hass, DOMAIN,'review_bill',review_bill,schema=vol.Schema({vol.Required('invoice'):str,vol.Required('decision'):vol.In(('approved','excluded','review'))}))
    async_register_admin_service(hass, DOMAIN,'set_reimbursement',set_reimbursement,schema=vol.Schema({vol.Required('invoice'):str,vol.Required('amount'):vol.All(vol.Coerce(float),vol.Range(min=0)),
        vol.Optional("property_id"):str, vol.Optional("date"):str, vol.Optional("note"):str}))
    async_register_admin_service(hass, DOMAIN,'sync',sync,schema=vol.Schema({vol.Optional('source_id'):str}))
    async_register_admin_service(hass, DOMAIN,'retry_failed',retry,schema=vol.Schema({vol.Optional('source_id'):str}))
    for service,operation in [('archive_bill','archive'),('unarchive_bill','unarchive'),('remove_bill','remove'),('restore_bill','restore')]:
        schema={vol.Required('invoice'):str}
        if operation=='remove':
            schema[vol.Required('confirm')]=vol.In([True])
        async_register_admin_service(hass,DOMAIN,service,lifecycle(operation),schema=vol.Schema(schema))
    async_register_admin_service(hass, DOMAIN,'assign_supply',assign_supply,schema=vol.Schema({
        vol.Required('invoice'):str,vol.Required('supply_id'):str,vol.Optional('apply_rule',default=False):bool}))
    async_register_admin_service(hass, DOMAIN,'set_invoice_share',set_invoice_share,schema=vol.Schema({
        vol.Required('invoice'):str,vol.Required('percent'):vol.Any(str,int,float)}))
    async def supplier_payment(call):
        try:
            await coordinator.manage(call.data["invoice"], "supplier_payment", {
                "amount_cents": int(Decimal(str(call.data["amount"])) * 100),
                "date": call.data["date"], "note":call.data.get("note","")}, call.context.user_id)
        except (ValueError, KeyError) as exc:
            raise HomeAssistantError(str(exc)) from exc

    def currency(value):
        try:
            money(value)
        except ValueError as exc:
            raise vol.Invalid("Invalid amount") from exc
        return str(value).replace(",",".")
    async_register_admin_service(hass, DOMAIN, "set_supplier_payment", supplier_payment, schema=vol.Schema({
        vol.Required("invoice"):str, vol.Required("amount"):currency, vol.Required("date"):str, vol.Optional("note"):str}))
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True

async def _async_reload(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)

async def async_unload_entry(hass, entry):
    if entry.data.get("kind") == "drive":
        entry.runtime_data = None
        return True
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.close_aqp_clients()
    for service in ('get_statement','set_supplier_payment','review_bill','set_reimbursement','sync','retry_failed','assign_supply','set_invoice_share','archive_bill','unarchive_bill','remove_bill','restore_bill'):
        hass.services.async_remove(DOMAIN,service)
    return True


async def async_remove_entry(hass, entry):
    if entry.data.get("kind") != "drive":
        from homeassistant.helpers.storage import Store
        import re
        from homeassistant.helpers import issue_registry as ir
        import hashlib
        prefix = "utility_bills." + entry.entry_id
        ledger = await Store(hass, 1, prefix, private=True).async_load() or {}
        for sid in set(ledger.get("sources", {})) | {"aqp_native"}:
            if re.fullmatch(r"aqp_native(?:_[a-f0-9]{32})?|edison_[a-f0-9]{32}|windtre_native(?:_[a-f0-9]{32})?", sid):
                await Store(hass, 1, prefix + "." + sid, private=True).async_remove()
            issue = "auth_" + hashlib.sha256(f"{entry.entry_id}:{sid}".encode()).hexdigest()
            ir.async_delete_issue(hass, DOMAIN, issue)
