from datetime import date
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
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
        return self.async_show_form(step_id='user', data_schema=vol.Schema({
            vol.Required('email'): str,
            vol.Required('password'): selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
            vol.Required('folder', default='Bollette'): str,
            vol.Required('start_date', default=date(date.today().year,1,1).isoformat()): selector.DateSelector(),
        }), errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return BillsOptionsFlow()


class BillsOptionsFlow(config_entries.OptionsFlow):
    @property
    def coordinator(self):
        return self.config_entry.runtime_data

    async def async_step_init(self, user_input=None):
        if not hasattr(self.config_entry, 'runtime_data'):
            return self.async_abort(reason='not_loaded')
        options = ['import_settings', 'add_supply']
        if self.coordinator.db['supplies']:
            options.append('choose_supply')
        return self.async_show_menu(step_id='init', menu_options=options)

    async def async_step_import_settings(self, user_input=None):
        current = {**self.config_entry.data, **self.config_entry.options}
        if user_input is not None:
            # Preserve old settings for rollback; v0.2 does not use them after migration.
            return self.async_create_entry(title='', data={**self.config_entry.options, **user_input})
        return self.async_show_form(step_id='import_settings', data_schema=vol.Schema({
            vol.Required('start_date', default=current['start_date']): selector.DateSelector(),
        }))

    async def async_step_add_supply(self, user_input=None):
        return await self._supply_form('add_supply', user_input, None)

    async def async_step_choose_supply(self, user_input=None):
        supplies = self.coordinator.db['supplies']
        if not supplies:
            return await self.async_step_add_supply()
        if user_input is not None:
            self._supply_id = user_input['supply_id']
            return await self.async_step_edit_supply()
        options = [
            {'value': sid, 'label': s['name'] + (' · ' + s['contract_id'][-6:] if s['contract_id'] else '') + (' [active]' if s['active'] else ' [inactive]')}
            for sid, s in supplies.items()
        ]
        return self.async_show_form(step_id='choose_supply', data_schema=vol.Schema({
            vol.Required('supply_id'): selector.SelectSelector(selector.SelectSelectorConfig(options=options)),
        }))

    async def async_step_edit_supply(self, user_input=None):
        return await self._supply_form('edit_supply', user_input, self._supply_id)

    async def _supply_form(self, step, user_input, sid):
        previous = self.coordinator.db['supplies'].get(sid, {})
        defaults = user_input if user_input is not None else previous
        errors = {}
        if user_input is not None:
            try:
                await self.coordinator.save_supply(user_input, sid)
            except (ValueError, KeyError):
                errors['base'] = 'invalid_supply'
            else:
                return self.async_create_entry(title='', data=dict(self.config_entry.options))
        schema = vol.Schema({
            vol.Required('name', default=defaults.get('name','')): str,
            vol.Required('provider', default=defaults.get('provider','')): str,
            vol.Required('utility', default=defaults.get('utility','')): str,
            vol.Optional('contract_id', default=defaults.get('contract_id','')): str,
            vol.Optional('property', default=defaults.get('property','')): str,
            vol.Required('percent', default=defaults.get('percent','0.00')): str,
            vol.Required('active', default=defaults.get('active',False)): bool,
        })
        return self.async_show_form(step_id=step, data_schema=schema, errors=errors)
