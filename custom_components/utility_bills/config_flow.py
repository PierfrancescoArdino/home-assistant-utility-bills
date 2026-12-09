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
            vol.Required('start_date', default=date(date.today().year,1,1).isoformat()): selector.DateSelector(),
            vol.Required('electricity', default=100): vol.All(vol.Coerce(int), vol.Range(min=0,max=100)),
            vol.Required('gas', default=100): vol.All(vol.Coerce(int), vol.Range(min=0,max=100)),
            vol.Required('water', default=50): vol.All(vol.Coerce(int), vol.Range(min=0,max=100)),
            vol.Required('condominium', default=50): vol.All(vol.Coerce(int), vol.Range(min=0,max=100)),
        })
        return self.async_show_form(step_id='user', data_schema=schema, errors=errors)

    @staticmethod
    def async_get_options_flow(config_entry):
        return BillsOptionsFlow()


class BillsOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        current = {**self.config_entry.data, **self.config_entry.options}
        if user_input is not None:
            return self.async_create_entry(title='', data=user_input)
        return self.async_show_form(step_id='init', data_schema=vol.Schema({
            vol.Required('start_date', default=current['start_date']): selector.DateSelector(),
            vol.Required('electricity', default=current['electricity']): vol.All(vol.Coerce(int), vol.Range(min=0,max=100)),
            vol.Required('gas', default=current['gas']): vol.All(vol.Coerce(int), vol.Range(min=0,max=100)),
            vol.Required('water', default=current['water']): vol.All(vol.Coerce(int), vol.Range(min=0,max=100)),
            vol.Required('condominium', default=current['condominium']): vol.All(vol.Coerce(int), vol.Range(min=0,max=100)),
        }))
