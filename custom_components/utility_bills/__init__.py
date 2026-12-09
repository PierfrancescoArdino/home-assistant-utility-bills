import voluptuous as vol
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from homeassistant.const import Platform
from homeassistant.components.http import StaticPathConfig
from . import api
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service import async_register_admin_service
from .coordinator import BillsCoordinator

DOMAIN = 'utility_bills'
PLATFORMS = [Platform.SENSOR]

async def async_setup(hass, config):
    api.register(hass)
    await hass.http.async_register_static_paths([StaticPathConfig(
        '/utility_bills_static/utility-bills-card.js',
        str(Path(__file__).parent / 'frontend' / 'utility-bills-card.js'), False)])
    return True


async def async_setup_entry(hass, entry):
    coordinator = BillsCoordinator(hass,entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry,PLATFORMS)

    async def review_bill(call):
        try:
            await coordinator.change(call.data['invoice'],decision=call.data['decision'],actor=call.context.user_id)
        except (KeyError,ValueError) as exc:
            raise HomeAssistantError('Invalid invoice or status') from exc

    async def set_reimbursement(call):
        try:
            amount=int((Decimal(str(call.data['amount']))*100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
            await coordinator.change(call.data['invoice'],amount=amount,actor=call.context.user_id)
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
        await coordinator.async_request_refresh()

    async def retry(call):
        await coordinator.retry()

    async_register_admin_service(hass, DOMAIN,'review_bill',review_bill,schema=vol.Schema({vol.Required('invoice'):str,vol.Required('decision'):vol.In(('approved','excluded','review'))}))
    async_register_admin_service(hass, DOMAIN,'set_reimbursement',set_reimbursement,schema=vol.Schema({vol.Required('invoice'):str,vol.Required('amount'):vol.All(vol.Coerce(float),vol.Range(min=0))}))
    async_register_admin_service(hass, DOMAIN,'sync',sync)
    async_register_admin_service(hass, DOMAIN,'retry_failed',retry)
    async_register_admin_service(hass, DOMAIN,'assign_supply',assign_supply,schema=vol.Schema({
        vol.Required('invoice'):str,vol.Required('supply_id'):str,vol.Optional('apply_rule',default=False):bool}))
    async_register_admin_service(hass, DOMAIN,'set_invoice_share',set_invoice_share,schema=vol.Schema({
        vol.Required('invoice'):str,vol.Required('percent'):vol.Any(str,int,float)}))
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True

async def _async_reload(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)

async def async_unload_entry(hass, entry):
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    for service in ('review_bill','set_reimbursement','sync','retry_failed','assign_supply','set_invoice_share'):
        hass.services.async_remove(DOMAIN,service)
    return True
