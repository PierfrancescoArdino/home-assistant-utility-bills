from datetime import date
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
import logging
from homeassistant.helpers.config_entry_oauth2_flow import AbstractOAuth2FlowHandler
from .registry import validate_source
from .sharing import TYPES, canonical_utility

DOMAIN = 'utility_bills'

class ConfigFlow(AbstractOAuth2FlowHandler, domain=DOMAIN):
    DOMAIN = DOMAIN
    logger = logging.getLogger(__name__)

    @property
    def extra_authorize_data(self):
        params = {"scope": "https://www.googleapis.com/auth/drive.file", "access_type": "offline", "prompt": "consent"}
        if self.source == "reconfigure":
            params.update(trigger_onepick="true", allow_multiple="true", allow_folder_selection="true",
                          mimetypes="application/vnd.google-apps.folder")
        return params

    async def async_step_reconfigure(self, user_input=None):
        entry = self._get_reconfigure_entry()
        if entry.data.get("kind") != "drive":
            return self.async_abort(reason="not_supported")
        self.picker_settings = {k: entry.data[k] for k in ("project_number", "picker_key")}
        self.context["auth_implementation"] = entry.data["auth_implementation"]
        return await self.async_step_pick_implementation()

    async def async_step_drive(self, user_input=None):
        await self.async_set_unique_id("utility_bills_drive")
        self._abort_if_unique_id_configured()
        errors = {}
        if user_input is not None:
            project = user_input["project_number"].strip()
            key = user_input["picker_key"].strip()
            if project.isascii() and project.isdigit() and key:
                self.picker_settings = {"project_number": project, "picker_key": key}
                return await self.async_step_pick_implementation()
            errors["base"] = "invalid_picker"
        return self.async_show_form(step_id="drive", errors=errors, data_schema=vol.Schema({
            vol.Required("project_number"): str, vol.Required("picker_key"): str}))

    async def async_step_reauth(self, entry_data):
        self.picker_settings = {k: entry_data[k] for k in ("project_number","picker_key")}
        return await self.async_step_pick_implementation()

    async def async_oauth_create_entry(self, data):
        data.update(self.picker_settings, kind="drive")
        if self.source == "reconfigure":
            return self.async_update_reload_and_abort(self._get_reconfigure_entry(), data_updates=data)
        if self.source == "reauth":
            return self.async_update_reload_and_abort(self._get_reauth_entry(), data_updates=data)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title="Utility Bills · Google Drive", data=data)

    VERSION = 1

    async def async_step_user(self, user_input=None):
        if any(e.data.get("kind") != "drive" for e in self._async_current_entries()):
            return await self.async_step_drive()
        await self.async_set_unique_id("utility_bills_ledger")
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title="Utility Bills", data={"kind":"ledger"})
        return self.async_show_form(step_id="user", data_schema=vol.Schema({}))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return BillsOptionsFlow()


class BillsOptionsFlow(config_entries.OptionsFlow):
    @property
    def coordinator(self):
        return self.config_entry.runtime_data

    async def async_step_init(self, user_input=None):
        if self.config_entry.data.get('kind') == 'drive':
            return self.async_abort(reason='drive_options')
        if not hasattr(self.config_entry, 'runtime_data'):
            return self.async_abort(reason='not_loaded')
        options = ['edison_test','add_source','folder_source','add_property','add_supply']
        if any(s.get('kind','imap') == 'imap' for s in self.coordinator.db['sources'].values()):
            options.insert(0,'choose_source')
        if self.coordinator.db['properties']:
            options.insert(2,'choose_property')
        if self.coordinator.db['supplies']:
            options.append('choose_supply')
            if self.coordinator.db['properties']:
                options.append('link_property')
        return self.async_show_menu(step_id='init', menu_options=options)

    async def async_step_edison_test(self, user_input=None):
        from .edison import check_access

        errors = {}
        if user_input is not None:
            error, counts = await check_access(user_input["token"].strip())
            if not error:
                return self.async_abort(reason="edison_result", description_placeholders=counts)
            errors["base"] = error
        return self.async_show_form(
            step_id="edison_test", errors=errors,
            data_schema=vol.Schema({
                vol.Required("token"): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
            }),
        )

    async def async_step_folder_source(self, user_input=None):
        if user_input is not None:
            await self.coordinator.configure_inbox(user_input["active"], user_input["myaqp"])
            return self.async_create_entry(title="", data=dict(self.config_entry.options))
        return self.async_show_form(step_id="folder_source", data_schema=vol.Schema({
            vol.Required("active", default=self.coordinator.db["sources"].get("folder", {}).get("active",False)):bool,
            vol.Required("myaqp",default=self.coordinator.db["sources"].get("myaqp",{}).get("active",False)):bool
        }), description_placeholders={"path":str(self.coordinator.inbox)})

    async def async_step_add_source(self,user_input=None):
        return await self._source_form('add_source',user_input,None)

    async def async_step_choose_source(self,user_input=None):
        if user_input is not None:
            self._source_id=user_input['source_id']
            return await self.async_step_edit_source()
        options=[{'value':sid,'label':s['name']+(' [active]' if s['active'] else ' [inactive]')}
                 for sid,s in self.coordinator.db['sources'].items() if s.get('kind','imap')=='imap']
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
                new_pid=await self.coordinator.save_property(user_input,pid)
            except (ValueError,KeyError):
                errors['base']='invalid_property'
            else:
                if pid is None:
                    self._new_property_id=new_pid
                    return await self.async_step_property_next()
                return self.async_create_entry(title='',data=dict(self.config_entry.options))
        return self.async_show_form(step_id=step,data_schema=vol.Schema({
            vol.Required('name',default=defaults.get('name','')):str,
            vol.Required('active',default=defaults.get('active',True)):bool,
        }),errors=errors)

    async def async_step_property_next(self,user_input=None):
        options=['new_property_supply','finish_property']
        if self.coordinator.db['supplies']:
            options.insert(1,'link_existing_supply')
        return self.async_show_menu(step_id='property_next',menu_options=options)

    async def async_step_finish_property(self,user_input=None):
        return self.async_create_entry(title='',data=dict(self.config_entry.options))

    async def async_step_new_property_supply(self,user_input=None):
        return await self._supply_form('new_property_supply',user_input,None)

    async def async_step_link_property(self,user_input=None):
        if user_input is not None:
            self._new_property_id=user_input['property_id']
            return await self.async_step_link_existing_supply()
        options=[{'value':pid,'label':prop['name']} for pid,prop in self.coordinator.db['properties'].items()]
        return self.async_show_form(step_id='link_property',data_schema=vol.Schema({
            vol.Required('property_id'):selector.SelectSelector(selector.SelectSelectorConfig(options=options))}))

    async def async_step_link_existing_supply(self,user_input=None):
        if user_input is not None:
            self._link_supply_id=user_input['supply_id']
            return await self.async_step_link_share()
        options=[{'value':sid,'label':s['name']+((' · '+s['comment']) if s.get('comment') else '')}
                 for sid,s in self.coordinator.db['supplies'].items()]
        return self.async_show_form(step_id='link_existing_supply',data_schema=vol.Schema({
            vol.Required('supply_id'):selector.SelectSelector(selector.SelectSelectorConfig(options=options))}))

    async def async_step_link_share(self,user_input=None):
        pid=self._new_property_id
        sid=self._link_supply_id
        supply=self.coordinator.db['supplies'][sid]
        existing=supply.get('shared_properties',{})
        primary=supply.get('property_id','')
        role='primary' if not primary or primary==pid else 'cost'
        if pid in existing:
            role='cost'
        errors={}
        if user_input is not None:
            values=dict(supply)
            links=dict(existing)
            try:
                mode=user_input['role']
                if mode=='primary':
                    if primary and primary!=pid:
                        raise ValueError('Primary property already assigned')
                    links.pop(pid,None)
                    values.update(property_id=pid,percent=user_input['percent'],assign_history=user_input['history'])
                elif mode=='cost':
                    if primary==pid:
                        raise ValueError('Already primary property')
                    links[pid]=user_input['percent']
                    if user_input['history']:
                        values['shared_history_pid']=pid
                elif mode=='unlink':
                    if pid not in links:
                        raise ValueError('No secondary link')
                    links.pop(pid)
                values['shared_properties']=links
                await self.coordinator.save_supply(values,sid)
            except (ValueError,KeyError):
                errors['base']='invalid_link'
            else:
                return self.async_create_entry(title='',data=dict(self.config_entry.options))
        return self.async_show_form(step_id='link_share',data_schema=vol.Schema({
            vol.Required('role',default=role):selector.SelectSelector(selector.SelectSelectorConfig(
                options=['primary','cost','unlink'],translation_key='link_role')),
            vol.Required('percent',default=existing.get(pid,supply['percent'] if role=='primary' else '0.00')):str,
            vol.Required('history',default=False):bool,
        }),errors=errors,description_placeholders={'property':self.coordinator.db['properties'][pid]['name'],'supply':supply['name']})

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
        defaults = user_input if user_input is not None else dict(previous)
        if step=='new_property_supply' and user_input is None:
            defaults['property_id']=self._new_property_id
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
            vol.Required('utility',default=canonical_utility(defaults.get('utility','electricity'))):selector.SelectSelector(selector.SelectSelectorConfig(options=list(TYPES),custom_value=True,translation_key='utility_type')),
            vol.Optional('comment',default=defaults.get('comment','')):str,
            vol.Optional('contract_id', default=defaults.get('contract_id','')): str,
            vol.Optional('property_id',default=defaults.get('property_id','')):selector.SelectSelector(selector.SelectSelectorConfig(options=properties)),
            vol.Optional('assign_history',default=False):bool,
            vol.Required('percent', default=defaults.get('percent','0.00')): str,
            vol.Required('active', default=defaults.get('active',False)): bool,
        })
        return self.async_show_form(step_id=step, data_schema=schema, errors=errors)
