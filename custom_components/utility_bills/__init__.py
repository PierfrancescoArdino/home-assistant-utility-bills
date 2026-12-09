import voluptuous as vol
from decimal import Decimal, ROUND_HALF_UP
from homeassistant.const import Platform
from homeassistant.exceptions import HomeAssistantError
from .coordinator import BillsCoordinator

DOMAIN = 'utility_bills'
PLATFORMS = [Platform.SENSOR]

async def async_setup_entry(hass, entry):
    coordinator = BillsCoordinator(hass,entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry,PLATFORMS)

    async def review_bill(call):
        try:
            await coordinator.change(call.data['invoice'],decision=call.data['decision'])
        except (KeyError,ValueError) as exc:
            raise HomeAssistantError('Invalid invoice or status') from exc

    async def set_reimbursement(call):
        try:
            amount=int((Decimal(str(call.data['amount']))*100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
            await coordinator.change(call.data['invoice'],amount=amount)
        except (KeyError,ValueError,ArithmeticError) as exc:
            raise HomeAssistantError('Invalid invoice or reimbursement') from exc

    async def sync(call):
        await coordinator.async_request_refresh()

    async def retry(call):
        await coordinator.retry()

    hass.services.async_register(DOMAIN,'review_bill',review_bill,schema=vol.Schema({vol.Required('invoice'):str,vol.Required('decision'):vol.In(('approved','excluded','review'))}))
    hass.services.async_register(DOMAIN,'set_reimbursement',set_reimbursement,schema=vol.Schema({vol.Required('invoice'):str,vol.Required('amount'):vol.All(vol.Coerce(float),vol.Range(min=0))}))
    hass.services.async_register(DOMAIN,'sync',sync)
    hass.services.async_register(DOMAIN,'retry_failed',retry)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True

async def _async_reload(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)

async def async_unload_entry(hass, entry):
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    for service in ('review_bill','set_reimbursement','sync','retry_failed'):
        hass.services.async_remove(DOMAIN,service)
    return True
