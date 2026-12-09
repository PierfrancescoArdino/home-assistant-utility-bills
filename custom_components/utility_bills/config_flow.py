from datetime import date
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
from .mailbox import validate
from .registry import validate_source

DOMAIN = 'utility_bills'

class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason='single_instance_allowed')
        errors = {}
        if user_input is not None:
            try:
                source=validate_source({**user_input,'name':'Primary mailbox'})
                await self.hass.async_add_executor_job(validate, source)
            except Exception:
                errors['base'] = 'cannot_connect'
            else:
                return self.async_create_entry(title='Utility Bills', data=user_input)
        return self.async_show_form(step_id='user', data_schema=vol.Schema({
            vol.Required('host', default='imap.gmail.com'): str,
            vol.Required('port', default=993): vol.All(vol.Coerce(int),vol.Range(min=1,max=65535)),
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
        options = ['add_source','add_property','add_supply']
        if self.coordinator.db['sources']:
            options.insert(0,'choose_source')
        if self.coordinator.db['properties']:
            options.insert(2,'choose_property')
        if self.coordinator.db['supplies']:
            options.append('choose_supply')
        return self.async_show_menu(step_id='init', menu_options=options)

    async def async_step_add_source(self,user_input=None):
        return await self._source_form('add_source',user_input,None)

    async def async_step_choose_source(self,user_input=None):
        if user_input is not None:
            self._source_id=user_input['source_id']
            return await self.async_step_edit_source()
        options=[{'value':sid,'label':s['name']+(' [active]' if s['active'] else ' [inactive]')}
                 for sid,s in self.coordinator.db['sources'].items()]
        return self.async_show_form(step_id='choose_source',data_schema=vol.Schema({
            vol.Required('source_id'):selector.SelectSelector(selector.SelectSelectorConfig(options=options))}))

    async def async_step_edit_source(self,user_input=None):
        return await self._source_form('edit_source',user_input,self._source_id)

    async def _source_form(self,step,user_input,sid):
        previous=self.coordinator.db['sources'].get(sid,{})
        defaults=user_input if user_input is not None else previous
        errors={}
        if user_input is not None:
            try:
                await self.coordinator.save_source(user_input,sid)
            except Exception:
                errors['base']='invalid_source'
            else:
                return self.async_create_entry(title='',data=dict(self.config_entry.options))
        password_selector=selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))
        password_field=vol.Optional('password') if sid else vol.Required('password')
        schema=vol.Schema({
            vol.Required('name',default=defaults.get('name','')):str,
            vol.Required('host',default=defaults.get('host','imap.gmail.com')):str,
            vol.Required('port',default=defaults.get('port',993)):vol.All(vol.Coerce(int),vol.Range(min=1,max=65535)),
            vol.Required('email',default=defaults.get('email','')):str,
            password_field:password_selector,
            vol.Required('folder',default=defaults.get('folder','Bollette')):str,
            vol.Required('start_date',default=defaults.get('start_date',date(date.today().year,1,1).isoformat())):selector.DateSelector(),
            vol.Required('gmail_app_password',default=defaults.get('gmail_app_password',False)):bool,
            vol.Required('active',default=defaults.get('active',True)):bool,
        })
        return self.async_show_form(step_id=step,data_schema=schema,errors=errors)

    async def async_step_add_property(self,user_input=None):
        return await self._property_form('add_property',user_input,None)

    async def async_step_choose_property(self,user_input=None):
        if user_input is not None:
            self._property_id=user_input['property_id']
            return await self.async_step_edit_property()
        options=[{'value':pid,'label':p['name']} for pid,p in self.coordinator.db['properties'].items()]
        return self.async_show_form(step_id='choose_property',data_schema=vol.Schema({
            vol.Required('property_id'):selector.SelectSelector(selector.SelectSelectorConfig(options=options))}))

    async def async_step_edit_property(self,user_input=None):
        return await self._property_form('edit_property',user_input,self._property_id)

    async def _property_form(self,step,user_input,pid):
        defaults=user_input if user_input is not None else self.coordinator.db['properties'].get(pid,{})
        errors={}
        if user_input is not None:
            try:
                await self.coordinator.save_property(user_input,pid)
            except (ValueError,KeyError):
                errors['base']='invalid_property'
            else:
                return self.async_create_entry(title='',data=dict(self.config_entry.options))
        return self.async_show_form(step_id=step,data_schema=vol.Schema({
            vol.Required('name',default=defaults.get('name','')):str,
            vol.Required('active',default=defaults.get('active',True)):bool,
        }),errors=errors)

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
        properties=[{'value':'','label':'—'}]+[{'value':pid,'label':p['name']+(' [inactive]' if not p['active'] else '')} for pid,p in self.coordinator.db['properties'].items()]
        schema = vol.Schema({
            vol.Required('name', default=defaults.get('name','')): str,
            vol.Required('provider', default=defaults.get('provider','')): str,
            vol.Required('utility', default=defaults.get('utility','')): str,
            vol.Optional('contract_id', default=defaults.get('contract_id','')): str,
            vol.Optional('property_id',default=defaults.get('property_id','')):selector.SelectSelector(selector.SelectSelectorConfig(options=properties)),
            vol.Optional('assign_history',default=False):bool,
            vol.Required('percent', default=defaults.get('percent','0.00')): str,
            vol.Required('active', default=defaults.get('active',False)): bool,
        })
        return self.async_show_form(step_id=step, data_schema=schema, errors=errors)
