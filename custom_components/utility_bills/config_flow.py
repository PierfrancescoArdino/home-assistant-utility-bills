from datetime import date
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector
from .mailbox import validate

DOMAIN = 'utility_bills'

class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason='single_instance_allowed')
        errors = {}
        if user_input is not None:
            try:
                await self.hass.async_add_executor_job(validate, user_input)
            except Exception:
                errors['base'] = 'cannot_connect'
            else:
                return self.async_create_entry(title='Utility Bills', data=user_input)
        schema = vol.Schema({
            vol.Required('email'): str,
            vol.Required('password'): selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
            vol.Required('folder', default='Bollette'): str,
            vol.Required('start_date', default=date.today().isoformat()): selector.DateSelector(),
            vol.Required('electricity', default=100): vol.All(vol.Coerce(int), vol.Range(min=0,max=100)),
            vol.Required('gas', default=100): vol.All(vol.Coerce(int), vol.Range(min=0,max=100)),
            vol.Required('water', default=50): vol.All(vol.Coerce(int), vol.Range(min=0,max=100)),
            vol.Required('condominium', default=50): vol.All(vol.Coerce(int), vol.Range(min=0,max=100)),
        })
        return self.async_show_form(step_id='user', data_schema=schema, errors=errors)
