from datetime import date
from uuid import uuid4
from .providers import is_windtre
from decimal import Decimal
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
import logging
from homeassistant.helpers.config_entry_oauth2_flow import AbstractOAuth2FlowHandler
from .registry import validate_source
from .sharing import TYPES, canonical_utility, split_properties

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
            name = user_input.get("home", "").strip()
            if len(name) <= 100:
                return self.async_create_entry(title="Utility Bills", data={"kind":"ledger", "first_home": name})
        return self.async_show_form(step_id="user", data_schema=vol.Schema({vol.Optional("home"): str}),
            errors={"base": "invalid_home"} if user_input is not None else {})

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
        db = self.coordinator.db
        if (self.config_entry.data.get("first_home") and not self.config_entry.options.get("guided_done")
                and not db["sources"] and not db["supplies"] and not getattr(self, "_skip_intro", False)):
            self._skip_intro = True
            return self.async_show_menu(step_id="init", description_placeholders={"guide":
                "Scegli una connessione. Le nuove forniture saranno interamente a carico del primo immobile, senza rimborso. Potrai cambiare le quote in seguito." if self._it else
                "Select a connection. New supplies default to the first property without reimbursement. You can edit shares later."}, menu_options=[
                "edison_account", "windtre_energy", "aqp_add", "add_source", "skip_intro"])
        return self.async_show_menu(step_id="init", description_placeholders={"guide":
            "Gestisci immobili e quote. Per collegare Edison, WINDTRE, MyAQP o la posta scegli Connessioni." if self._it else
            "Manage properties and shares. Choose Connections for Edison, WINDTRE, MyAQP or email."}, menu_options=[
            "homes", "contracts", "connections", "archive", "advanced"])

    async def async_step_first_water(self, user_input=None):
        return self.async_show_menu(step_id="first_water", menu_options=["aqp_native","skip_intro"])

    async def async_step_skip_intro(self, user_input=None):
        return self.async_create_entry(title="", data=dict(self.config_entry.options, guided_done=True))

    async def async_step_homes(self, user_input=None):
        opts = ["choose_property"] if self.coordinator.db["properties"] else []
        return self.async_show_menu(step_id="homes", menu_options=opts + ["add_property"])

    async def async_step_contracts(self, user_input=None):
        db = self.coordinator.db
        opts = []
        if db["supplies"]:
            opts.append("choose_supply")
            if db["properties"]:
                opts.append("link_property")
        return self.async_show_menu(step_id="contracts", menu_options=opts + ["add_supply"])

    async def async_step_connections(self, user_input=None):
        sources = self.coordinator.db["sources"]
        opts = ["edison_account", "aqp_home", "windtre_energy"]
        if self._manageable():
            opts.insert(0, "manage_connection")
        if any(s.get("kind", "imap") == "imap" for s in sources.values()):
            opts.append("choose_source")
        opts.append("add_source")
        lines = []
        for sid, source in sources.items():
            if not source["active"] or source.get("kind") in ("folder", "myaqp"):
                continue
            state = self.coordinator.db["source_health"].get(sid, {}).get("state")
            label = {"ok": "OK", "auth_required": "Accedi" if self._it else "Sign in",
                     "error": "Errore" if self._it else "Error"}.get(state, "…")
            kind = source.get("provider", "email").upper()
            lines.append(f"- {kind} · {label}")
        return self.async_show_menu(step_id="connections", menu_options=opts,
            description_placeholders={"status": "\n".join(lines) or "—"})

    async def async_step_windtre_account(self, user_input=None):
        profiles = {k: v["name"] for k, v in self.coordinator.db["sources"].items() if is_windtre(k)}
        errors = {}
        if user_input:
            pick = user_input["profile"]
            if pick in profiles:
                self._wind_sid = pick
                return await self.async_step_windtre_energy()
            label = user_input.get("name", "").strip()
            if pick == "new" and label and label.casefold() not in {v.casefold() for v in profiles.values()}:
                self._wind_sid = "windtre_native_" + uuid4().hex
                self._wind_name = label
                return await self.async_step_windtre_energy()
            errors["name"] = "windtre_name"
        options = [dict(value="new", label="Aggiungi profilo" if self._it else "Add profile")]
        options.extend(dict(value=k, label=v) for k, v in profiles.items())
        return self.async_show_form(step_id="windtre_account", errors=errors, data_schema=vol.Schema({
            vol.Required("profile", default="new"): selector.SelectSelector(
                selector.SelectSelectorConfig(options=options)),
            vol.Optional("name"): vol.All(str, vol.Length(max=60))}))

    async def async_step_windtre_energy(self, user_input=None):
        sources = self.coordinator.db["sources"]
        if not getattr(self, "_wind_sid", None):
            if any(is_windtre(k) for k in sources):
                return await self.async_step_windtre_account()
            self._wind_sid = "windtre_native"
        self._wind_name = sources.get(self._wind_sid, {}).get("name",
            getattr(self, "_wind_name", "WINDTRE Luce e Gas"))
        from . import windtre_portal as wind
        errors = {}
        self._wind_token = self._wind_auth = self._wind_refresh = None
        if user_input is not None:
            try:
                token = wind.session_value(user_input["token"])
                authorization = wind.client_authorization(user_input["authorization"])
                from .windtre_session import valid
                grant = user_input.get("refresh_token", "").strip()
                if grant and not valid(grant):
                    raise wind.billing.BillingError("refresh_format")
                pairs = await wind.discover(token, authorization)
            except wind.billing.BillingError as exc:
                reason = str(exc)
                errors["base"] = "windtre_" + reason if reason in (
                    "http_401", "http_403", "refresh_format", "client_format", "format", "session", "expired", "rate_limited"
                ) else "windtre_error"
            except Exception:
                errors["base"] = "windtre_error"
            else:
                if not pairs:
                    return self.async_abort(reason="windtre_no_supply")
                self._wind_token, self._wind_auth, self._wind_refresh = token, authorization, grant
                points = wind.local_points(self.coordinator.db)
                busy = {points.get(i) for k, v in sources.items() if is_windtre(k) and k != self._wind_sid
                        for i in v.get("selected", [])}
                previous = sources.get(self._wind_sid, {}).get("selected", [])
                if previous and not any(points.get(i) in pairs for i in previous):
                    return self.async_abort(reason="windtre_conflict")
                self._wind_choices = {str(i): pair for i, pair in enumerate(pairs) if pair not in busy}
                if not self._wind_choices:
                    return self.async_abort(reason="windtre_conflict")
                return await self.async_step_windtre_select()
        hidden = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))
        return self.async_show_form(step_id="windtre_energy", errors=errors,
            data_schema=vol.Schema({vol.Required("token"): hidden,
                                    vol.Required("authorization"): hidden,
                                    vol.Optional("refresh_token"): hidden}))

    def _wind_label(self, pair):
        kind, point = pair
        label = ("Luce" if self._it else "Electricity") if kind == "electricity" else "Gas"
        return label + " · " + ("POD" if kind == "electricity" else "PDR") + " …" + point[-6:]

    async def async_step_windtre_select(self, user_input=None):
        from .windtre_portal import local_points
        db = self.coordinator.db
        local = {pair: sid for sid, pair in local_points(db).items()}
        previous = db["sources"].get(self._wind_sid, {}).get("selected", [])
        errors = {}
        if user_input is not None:
            keys = user_input["selected"]
            if keys and len(set(keys)) == len(keys) and set(keys) <= self._wind_choices.keys():
                self._wind_pairs = [self._wind_choices[k] for k in keys]
                self._wind_new = [pair for pair in self._wind_pairs if pair not in local]
                self._wind_maps = {}
                return await self.async_step_windtre_map()
            errors["base"] = "windtre_selection"
        options, defaults = [], []
        for key, pair in self._wind_choices.items():
            sid = local.get(pair)
            hint = db["supplies"][sid]["name"] if sid else ("Nuova" if self._it else "New")
            options.append(dict(value=key, label=self._wind_label(pair) + " · " + hint))
            if sid in previous:
                defaults.append(key)
        return self.async_show_form(step_id="windtre_select", errors=errors,
            data_schema=vol.Schema({vol.Required("selected", default=defaults):
                selector.SelectSelector(selector.SelectSelectorConfig(options=options, multiple=True,
                    mode=selector.SelectSelectorMode.LIST))}))

    async def async_step_windtre_map(self, user_input=None):
        homes = [{"value": k, "label": v["name"]}
                 for k, v in self.coordinator.db["properties"].items() if v["active"]]
        errors = {}
        if user_input is not None:
            pid = user_input["home"]
            if pid not in {h["value"] for h in homes}:
                errors["base"] = "windtre_selection"
            else:
                self._wind_maps[self._wind_new.pop(0)] = dict(
                    property_id="", percent="0.00", shared_properties={pid: "100.00"})
        if self._wind_new:
            if not homes:
                return self.async_abort(reason="windtre_no_home")
            return self.async_show_form(step_id="windtre_map", errors=errors,
                description_placeholders={"supply": self._wind_label(self._wind_new[0])},
                data_schema=vol.Schema({vol.Required("home"): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=homes))}))
        try:
            await self.coordinator.configure_windtre(
                self._wind_token, self._wind_pairs, self._wind_maps, authorization=self._wind_auth,
                refresh_token=self._wind_refresh, sid=self._wind_sid, name=self._wind_name)
        except (ValueError, KeyError):
            return self.async_abort(reason="windtre_conflict")
        finally:
            self._wind_token = self._wind_auth = self._wind_refresh = None
        return self.async_create_entry(title="", data=dict(self.config_entry.options))

    async def async_step_windtre_disconnect(self, user_input=None):
        if user_input and user_input.get("confirm"):
            await self.coordinator.configure_windtre(None, sid=self._managed)
            return self.async_create_entry(title="", data=dict(self.config_entry.options))
        return self.async_show_form(step_id="windtre_disconnect", data_schema=vol.Schema({
            vol.Required("confirm", default=False): bool}))

    async def async_step_archive(self, user_input=None):
        linked = any(e.data.get("kind") == "drive" for e in self.hass.config_entries.async_entries(DOMAIN))
        if user_input is not None:
            return await self.async_step_init()
        return self.async_show_form(step_id="archive", data_schema=vol.Schema({}),
            description_placeholders={"status": ("Collegato" if self._it else "Linked") if linked
                else ("Da collegare" if self._it else "Not linked")})

    async def async_step_advanced(self, user_input=None):
        from .aqp_setup import local_supplies
        opts = ["entity_profile", "edison_test"]
        if local_supplies(self.coordinator.db):
            opts.append("aqp_local")
        return self.async_show_menu(step_id="advanced", menu_options=opts + ["folder_source", "aqp_http"])

    async def async_step_entity_profile(self, user_input=None):
        if user_input is not None:
            if user_input.get("confirm"):
                from .profile import apply_profile
                apply_profile(self.hass, self.config_entry, user_input["compact"])
                return self.async_create_entry(title="", data=dict(self.config_entry.options,
                    compact=user_input["compact"]))
            return await self.async_step_init()
        from homeassistant.helpers import entity_registry as er
        rows = er.async_entries_for_config_entry(er.async_get(self.hass), self.config_entry.entry_id)
        counts = {"active": str(sum(r.disabled_by is None for r in rows)),
                  "automatic": str(sum(r.disabled_by == er.RegistryEntryDisabler.INTEGRATION for r in rows)),
                  "other": str(sum(r.disabled_by not in (None, er.RegistryEntryDisabler.INTEGRATION) for r in rows))}
        return self.async_show_form(step_id="entity_profile", description_placeholders=counts,
            data_schema=vol.Schema({
            vol.Required("compact", default=self.config_entry.options.get("compact", True)): bool, vol.Required("confirm", default=False): bool}))

    @property
    def _it(self):
        return self.hass.config.language.startswith("it")

    def _manageable(self):
        from .providers import is_native
        return {k: v for k, v in self.coordinator.db["sources"].items()
                if v.get("kind", "imap") == "imap" or is_native(k) or is_windtre(k) or
                (v.get("provider") == "edison" and "selected" in v)}

    async def async_step_manage_connection(self, user_input=None):
        sources = self._manageable()
        if user_input is not None:
            sid = user_input["source_id"]
            if sid not in sources:
                return await self.async_step_manage_connection()
            self._managed = sid
            return await self.async_step_connection_actions()
        paused = "In pausa" if self._it else "Paused"
        opts = [{"value": k, "label": v["name"] + (" · " + paused if not v["active"] else "")}
                for k, v in sources.items()]
        return self.async_show_form(step_id="manage_connection", data_schema=vol.Schema({
            vol.Required("source_id"): selector.SelectSelector(selector.SelectSelectorConfig(options=opts))}))

    async def async_step_connection_actions(self, user_input=None):
        sid = getattr(self, "_managed", None)
        source = self._manageable().get(sid)
        if not source:
            return await self.async_step_manage_connection()
        options = ["edit_connection", "toggle_connection"]
        if is_windtre(sid):
            self._wind_sid = sid
            options.append("windtre_disconnect")
        if source.get("provider") == "aqp" and source.get("kind") == "portal":
            self._aqp_sid = sid
            options.append("aqp_disconnect")
        status = ("Attivo" if self._it else "Active") if source["active"] else (
            "In pausa" if self._it else "Paused")
        return self.async_show_menu(step_id="connection_actions", menu_options=options,
            description_placeholders={"name": source["name"], "status": status})

    async def async_step_edit_connection(self, user_input=None):
        sid = self._managed
        source = self._manageable()[sid]
        if is_windtre(sid):
            self._wind_sid = sid
            return await self.async_step_windtre_energy()
        if source.get("kind", "imap") == "imap":
            self._source_id = sid
            return await self.async_step_edit_source()
        if source.get("provider") == "edison":
            self._eid, self._previous = sid, source
            return await self.async_step_edison_manage()
        self._aqp_sid = sid
        return await self.async_step_aqp_native()

    async def async_step_toggle_connection(self, user_input=None):
        source = self._manageable()[self._managed]
        if user_input is not None:
            await self.coordinator.set_source_active(self._managed, user_input["active"])
            return self.async_create_entry(title="", data=dict(self.config_entry.options))
        return self.async_show_form(step_id="toggle_connection",
            description_placeholders={"name": source["name"]},
            data_schema=vol.Schema({vol.Required("active", default=source["active"]): bool}))

    async def async_step_aqp_new(self, user_input=None):
        from uuid import uuid4
        self._aqp_sid = "aqp_native_" + uuid4().hex
        return await self.async_step_aqp_native()

    async def async_step_aqp_home(self, user_input=None):
        from .aqp_setup import local_supplies

        c = self.coordinator
        options = ["aqp_native"] if local_supplies(c.db) else []
        if "aqp_native" in c.db["sources"]:
            options.extend(["aqp_new", "aqp_disconnect"])
        if any(s.get("provider") == "aqp" and k in c.portal_clients
               for k, s in c.db["sources"].items()):
            options.append("aqp_account")
        if local_supplies(c.db):
            options.append("aqp_edit")
        options.append("aqp_add")
        return self.async_show_menu(step_id="aqp_home", menu_options=options)

    async def async_step_aqp_native(self, user_input=None):
        from . import aqp_native as native
        from .aqp_setup import available, local_supplies
        from .portals import ReauthenticationRequired

        c = self.coordinator
        if not local_supplies(c.db):
            return self.async_abort(reason="aqp_no_supply")
        sid = getattr(self, "_aqp_sid", "aqp_native")
        previous = await c.aqp_native_store(sid).async_load()
        name = c.db["sources"].get(sid, {}).get("name", "MyAQP HTTP")
        errors = {}
        if user_input is not None:
            try:
                secret = native.credentials(user_input, previous)
                rows = await native.discover(secret)
                choices = available(c.db, rows)
            except ReauthenticationRequired:
                errors["base"] = "aqp_expired"
            except (ValueError, KeyError, TypeError):
                errors["base"] = "aqp_mapping"
            except Exception:
                errors["base"] = "aqp_network"
            else:
                if not choices:
                    return self.async_abort(reason="aqp_no_supply")
                self._aqp_sid = sid
                self._native_name = user_input.get("name", "").strip()[:64] or name
                self._native_secret = secret
                self._aqp_choices = choices
                self._aqp_missing = len(rows) - len(choices)
                return await self.async_step_aqp_select()
        hidden = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))
        mapping = vol.Optional("mapping") if previous else vol.Required("mapping")
        return self.async_show_form(step_id="aqp_native", errors=errors,
            data_schema=vol.Schema({vol.Optional("name", default=name): str, mapping: hidden, vol.Required("session"): hidden,
                vol.Required("csrf"): hidden, vol.Optional("maintain", default=bool(previous and previous.get("maintain"))): bool}))

    async def async_step_aqp_disconnect(self, user_input=None):
        if user_input and user_input.get("confirm"):
            await self.coordinator.configure_native(None, sid=getattr(self, "_aqp_sid", "aqp_native"))
            return self.async_create_entry(title="", data=dict(self.config_entry.options))
        return self.async_show_form(step_id="aqp_disconnect", data_schema=vol.Schema({
            vol.Required("confirm", default=False): bool}))

    async def async_step_aqp_http(self, user_input=None):
        from . import aqp_manager as manager
        c = self.coordinator
        try:
            state, available = await c.aqp_connection()
            matches = manager.choices(c.db, available)
        except (OSError, KeyError, ValueError, TypeError):
            return self.async_abort(reason="aqp_unavailable")
        errors = {}
        current = c.db["sources"].get("aqp_http", {}).get("links", {})
        if user_input is not None:
            selected = user_input.get("supplies", [])
            if user_input.get("pause"):
                selected = []
            elif not selected:
                return await self.async_step_aqp_http()
            elif not user_input.get("confirm"):
                errors["base"] = "aqp_select"
            if not errors:
                try:
                    await c.configure_aqp_http(selected)
                except (OSError, KeyError, ValueError, TypeError):
                    errors["base"] = "aqp_changed"
                else:
                    return self.async_create_entry(title="", data=dict(self.config_entry.options))
        fields = {}
        if matches:
            labels = self._aqp_labels({k: None for k in matches})
            fields[vol.Optional("supplies", default=[k for k in current if k in matches])] = (
                selector.SelectSelector(selector.SelectSelectorConfig(
                    options=labels, multiple=True, mode=selector.SelectSelectorMode.LIST)))
            fields[vol.Optional("confirm", default=False)] = bool
        if current:
            fields[vol.Optional("pause", default=False)] = bool
        return self.async_show_form(step_id="aqp_http", data_schema=vol.Schema(fields),
            description_placeholders={"path": str(c.aqp_directory), "status": state,
                                      "matched":str(len(matches)), "total":str(len(available))},
            errors=errors)

    async def async_step_aqp_add(self, user_input=None):
        return await self._supply_form("aqp_add", user_input, None)

    async def async_step_aqp_edit(self, user_input=None):
        from .aqp_setup import local_supplies

        states = {sid: s["active"] for sid, s in local_supplies(self.coordinator.db).items()}
        if not states:
            return self.async_abort(reason="aqp_no_supply")
        if user_input is not None:
            self._aqp_supply = user_input["supply_id"]
            if self._aqp_supply not in states:
                return self.async_abort(reason="aqp_no_supply")
            return await self.async_step_aqp_details()
        return self.async_show_form(step_id="aqp_edit", data_schema=vol.Schema({
            vol.Required("supply_id"): selector.SelectSelector(selector.SelectSelectorConfig(
                options=self._aqp_labels(states, local=True), mode=selector.SelectSelectorMode.LIST))}))

    async def async_step_aqp_details(self, user_input=None):
        return await self._supply_form("aqp_details", user_input, self._aqp_supply)

    async def async_step_aqp_local(self, user_input=None):
        from .aqp_setup import check_local, local_supplies

        db = self.coordinator.db
        supplies = local_supplies(db)
        if not supplies:
            return self.async_abort(reason="aqp_no_supply")
        if user_input is not None:
            selected = user_input.get("supplies", [])
            if selected and set(selected) <= supplies.keys():
                counts = await self.hass.async_add_executor_job(
                    check_local, db, self.coordinator.directory, selected)
                return self.async_abort(reason="aqp_checked", description_placeholders=counts)
        choices = self._aqp_labels({k: s["active"] for k, s in supplies.items()}, local=True)
        return self.async_show_form(step_id="aqp_local", data_schema=vol.Schema({
            vol.Required("supplies", default=[k for k, s in supplies.items() if s["active"]]):
                selector.SelectSelector(selector.SelectSelectorConfig(
                    options=choices, multiple=True, mode=selector.SelectSelectorMode.LIST))
        }), errors={"base": "aqp_select"} if user_input is not None else {})

    def _aqp_labels(self, states, *, local=False):
        it = self.hass.config.language.startswith("it")
        labels = (("Attiva", "Disattivata" if local else "Cessata", "Stato ignoto") if it else
                  ("Active", "Disabled" if local else "Closed", "Unknown status"))
        options = []
        for sid, state in states.items():
            row = self.coordinator.db["supplies"][sid]
            status = labels[2 if state is None else 0 if state else 1]
            contract = row.get("contract_id")
            name = row["name"]
            if contract:
                suffix = "…" + contract[-4:]
                name = name.replace(contract, suffix) if contract in name else f"{name} · {suffix}"
            options.append({"value": sid, "label": f"{name} · {status}"})
        return options

    async def async_step_aqp_account(self, user_input=None):
        from .aqp_setup import available

        c = self.coordinator
        accounts = {k: v for k, v in c.db["sources"].items()
                    if v.get("kind") == "portal" and v.get("provider") == "aqp"
                    and k in c.portal_clients}
        if not accounts:
            return self.async_abort(reason="aqp_unavailable")
        if user_input is None:
            choices = [{"value": k, "label": v["name"]} for k, v in accounts.items()]
            return self.async_show_form(step_id="aqp_account", data_schema=vol.Schema({
                vol.Required("account"): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=choices))}))
        self._aqp_sid = user_input["account"]
        if self._aqp_sid not in accounts:
            return self.async_abort(reason="aqp_unavailable")
        self._aqp_client = c.portal_clients[self._aqp_sid]
        try:
            remote = await self._aqp_client.discover()
            self._aqp_choices = available(c.db, remote)
        except Exception:
            return self.async_abort(reason="aqp_unavailable")
        if not self._aqp_choices:
            return self.async_abort(reason="aqp_no_supply")
        self._aqp_missing = len(remote) - len(self._aqp_choices)
        return await self.async_step_aqp_select()

    async def async_step_aqp_select(self, user_input=None):
        errors = {}
        c = self.coordinator
        if user_input is not None:
            try:
                if getattr(self, "_native_secret", None) is not None:
                    await c.configure_native(self._native_secret, self._aqp_choices,
                        user_input.get("supplies", []), user_input.get("history", False),
                        sid=self._aqp_sid, name=self._native_name)
                    self._native_secret = None
                else:
                    await c.select_aqp(self._aqp_sid, self._aqp_client, self._aqp_choices,
                                       user_input.get("supplies", []), user_input.get("history", False))
            except ValueError:
                errors["base"] = "aqp_changed"
            else:
                return self.async_create_entry(title="", data=dict(self.config_entry.options))
        states = {k: v.active for k, v in self._aqp_choices.items() if k in c.db["supplies"]}
        if not states:
            return self.async_abort(reason="aqp_no_supply")
        defaults = [k for k in c.db["sources"].get(self._aqp_sid, {}).get("selected", []) if k in states]
        return self.async_show_form(step_id="aqp_select", errors=errors,
            description_placeholders={"missing": str(self._aqp_missing)},
            data_schema=vol.Schema({
                vol.Optional("supplies", default=defaults): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=self._aqp_labels(states), multiple=True,
                                                  mode=selector.SelectSelectorMode.LIST)),
                vol.Optional("history", default=False): bool,
            }))

    async def async_step_edison_account(self, user_input=None):
        from uuid import uuid4

        accounts = {k: v for k, v in self.coordinator.db["sources"].items()
                    if v.get("provider") == "edison" and "selected" in v}
        if user_input is not None:
            key = user_input["account"]
            self._eid = "edison_" + uuid4().hex if key == "new" else key
            self._previous = {} if key == "new" else accounts.get(key, {})
            if key == "test":
                return await self.async_step_edison_test()
            if key == "new":
                return await self.async_step_edison_login()
            return await self.async_step_edison_manage()
        italian = self.hass.config.language.startswith("it")
        labels = ({"ok": "Sincronizzato", "auth_required": "Accesso scaduto", "error": "Errore"}
                  if italian else {"ok": "Synced", "auth_required": "Sign in again", "error": "Error"})
        choices = []
        for sid, source in accounts.items():
            state = self.coordinator.db.get("source_health", {}).get(sid, {}).get("state", "…")
            label = labels.get(state, "In attesa" if italian else "Pending")
            count = len(source["selected"])
            unit = ("fornitura" if count == 1 else "forniture") if italian else ("supply" if count == 1 else "supplies")
            choices.append({"value": sid, "label": f"{source['name']} · {count} {unit} · {label}"})
        choices.append({"value": "new", "label": "Aggiungi un altro account Edison" if accounts and italian
                        else "Aggiungi account Edison" if italian else "Add Edison account"})
        choices.append({"value": "test", "label": "Verifica un token senza salvarlo" if italian
                        else "Test a token without saving it"})
        return self.async_show_form(step_id="edison_account", data_schema=vol.Schema({
            vol.Required("account", default=choices[0]["value"]): selector.SelectSelector(selector.SelectSelectorConfig(options=choices, mode=selector.SelectSelectorMode.LIST))
        }))

    async def async_step_edison_manage(self, user_input=None):
        if not self._previous:
            return self.async_abort(reason="edison_missing")
        return self.async_show_menu(step_id="edison_manage",
            description_placeholders={"account": self._previous["name"]},
            menu_options=["edison_settings", "edison_login", "edison_disconnect"])

    async def async_step_edison_disconnect(self, user_input=None):
        if not self._previous:
            return self.async_abort(reason="edison_missing")
        if user_input is not None:
            if not user_input.get("confirm"):
                return await self.async_step_edison_manage()
            if self.coordinator.db["sources"].get(self._eid) != self._previous:
                return self.async_abort(reason="edison_missing")
            await self.coordinator.configure_edison(self._eid, None, None, {})
            return self.async_create_entry(title="", data=dict(self.config_entry.options))
        return self.async_show_form(step_id="edison_disconnect",
            description_placeholders={"account": self._previous["name"]},
            data_schema=vol.Schema({vol.Required("confirm", default=False): bool}))

    async def async_step_edison_settings(self, user_input=None):
        return await self._edison_form("edison_settings", user_input, reuse=True)

    async def async_step_edison_login(self, user_input=None):
        return await self._edison_form("edison_login", user_input, reuse=False)

    async def _edison_form(self, step, user_input, *, reuse):
        from datetime import timedelta
        from .edison_portal import discover_supplies, client_id_hint
        from .portals import ReauthenticationRequired

        errors = {}
        previous = self._previous
        if previous and self.coordinator.db["sources"].get(self._eid) != previous:
            return self.async_abort(reason="edison_missing")
        if user_input is not None:
            try:
                name = user_input["name"].strip()
                start = date.fromisoformat(user_input["start"])
                if not 1 <= len(name) <= 64 or not date.today()-timedelta(days=3652) <= start <= date.today():
                    raise ValueError
            except ValueError:
                errors["base"] = "edison_range"
            if not errors:
                try:
                    if reuse:
                        secret = await self.coordinator.edison_store(self._eid).async_load() or {}
                    else:
                        secret = {k: user_input.get(k, "").strip()
                                  for k in ("token", "client_id", "refresh_token")}
                        if secret["refresh_token"] and not secret["client_id"]:
                            secret["client_id"] = client_id_hint(secret["token"])
                        secret["portal_renewal"] = user_input.get("portal_renewal", False)
                    if (bool(secret.get("client_id")) != bool(secret.get("refresh_token"))
                            or (secret.get("portal_renewal") and not secret.get("refresh_token"))):
                        errors["base"] = "edison_pair"
                    elif not secret.get("token"):
                        raise ReauthenticationRequired
                    else:
                        self._available = await discover_supplies(secret["token"])
                except ReauthenticationRequired:
                    errors["base"] = "edison_saved_expired" if reuse else "edison_auth"
                except Exception:
                    errors["base"] = "edison_failed"
            if not errors:
                self._secret = None if reuse else secret
                self._source = dict(kind="portal", provider="edison", active=True,
                                    name=name, start=start.isoformat())
                return await self.async_step_edison_select()
        defaults = user_input or previous
        schema = {
            vol.Required("name", default=defaults.get("name", "Edison")): str,
            vol.Required("start", default=defaults.get("start", (date.today()-timedelta(days=90)).isoformat())):
                selector.DateSelector(),
        }
        if not reuse:
            password = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))
            schema.update({vol.Required("token"): password,
                           vol.Optional("client_id"): str,
                           vol.Optional("refresh_token"): password,
                           vol.Optional("portal_renewal", default=defaults.get("portal_renewal", False)): bool})
        return self.async_show_form(step_id=step, data_schema=vol.Schema(schema), errors=errors)

    def _edison_label(self, item):
        from .supplies import find_supply
        db = self.coordinator.db
        sid = find_supply(db["supplies"], dict(provider="edison", utility=item["utility"],
                                              contract_id=item["point"]))
        supply = db["supplies"].get(sid, {})
        label = ("Luce" if self._it else "Electricity") if item["utility"] == "electricity" else "Gas"
        point = ("POD" if item["utility"] == "electricity" else "PDR") + " …" + item["point"][-6:]
        state = item.get("label", "").rsplit(" · ", 1)[-1]
        prop = db["properties"].get(supply.get("property_id"), {}).get("name")
        hint = prop or (("Già associata" if self._it else "Already linked") if sid
                        else ("Da associare" if self._it else "Set up"))
        return " · ".join(x for x in (label, point, state if state != "?" else "", hint) if x)

    async def async_step_edison_select(self, user_input=None):
        from .supplies import find_supply

        errors = {}
        if user_input is not None:
            codes = user_input["contracts"]
            if codes and len(set(codes)) == len(codes) and set(codes) <= self._available.keys():
                self._source["selected"] = [self._available[k] for k in codes]
                self._mapping = {}
                self._queue = []
                for item in self._source["selected"]:
                    if not find_supply(self.coordinator.db["supplies"], dict(
                            provider="edison", utility=item["utility"], contract_id=item["point"])):
                        self._queue.append(item)
                return await self.async_step_edison_map()
            errors["base"] = "edison_empty"
        choices = [{"value": k, "label": self._edison_label(v)} for k, v in self._available.items()]
        defaults = [x["code"] for x in self._previous.get("selected", [])
                    if self._available.get(x["code"], {}).get("point") == x["point"]]
        return self.async_show_form(step_id="edison_select", errors=errors, data_schema=vol.Schema({
            vol.Required("contracts", default=defaults): selector.SelectSelector(
                selector.SelectSelectorConfig(options=choices, multiple=True, mode=selector.SelectSelectorMode.LIST))}))

    async def async_step_edison_map(self, user_input=None):
        errors = {}
        homes = [k for k,v in self.coordinator.db["properties"].items() if v["active"]]
        if len(homes) == 1 and user_input is None:
            while self._queue:
                self._mapping[self._queue.pop(0)["code"]] = dict(property_id="", percent="0.00",
                    shared_properties={homes[0]: "100.00"})
        if user_input is not None:
            try:
                percent, links = self._split(user_input)
            except ValueError:
                errors["base"] = "invalid_split"
            else:
                self._mapping[self._queue.pop(0)["code"]] = dict(
                    property_id=user_input.get("property_id", ""), percent=percent, shared_properties=links)
        if not self._queue:
            return await self.async_step_edison_confirm()
        choices = [{"value": "", "label": "Nessun rimborso" if self._it else "No reimbursement"}] + [
            {"value": k, "label": v["name"]} for k, v in self.coordinator.db["properties"].items()
            if v.get("active")]
        return self.async_show_form(step_id="edison_map", errors=errors,
            description_placeholders={"supply": self._edison_label(self._queue[0])}, data_schema=vol.Schema({
                vol.Optional("property_id", default=(user_input or {}).get("property_id", "")): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=choices)),
                vol.Required("percent", default=(user_input or {}).get("percent", "0")): str,
                **self._extra_properties(user_input or {})}))

    def _extra_properties(self, values):
        choices = [{"value": k, "label": p["name"]} for k, p in self.coordinator.db["properties"].items()
                   if p.get("active")]
        if not choices:
            return {}
        existing = list(values.get("shared_properties", {}))
        return {vol.Optional("others", default=values.get("others", existing)):
                selector.SelectSelector(selector.SelectSelectorConfig(
                    options=choices, multiple=True, mode=selector.SelectSelectorMode.LIST))}

    def _split(self, values):
        return split_properties(values.get("property_id", ""), values["percent"],
                                values.get("others", []), self.coordinator.db["properties"])

    async def async_step_edison_confirm(self, user_input=None):
        errors = {}
        if user_input is not None and not user_input.get("confirm"):
            errors["base"] = "confirm_selection"
        if user_input is not None and user_input.get("confirm"):
            try:
                await self.coordinator.configure_edison(self._eid, self._source, self._secret, self._mapping)
            except (ValueError, KeyError):
                errors["base"] = "edison_duplicate"
            else:
                self._secret = None
                return self.async_create_entry(title="", data=dict(self.config_entry.options))
        lines = []
        props = self.coordinator.db["properties"]
        for item in self._source["selected"]:
            lines.append(self._edison_label(item))
            mapping = self._mapping.get(item["code"])
            if mapping:
                shares = dict(mapping["shared_properties"])
                if mapping["property_id"]:
                    shares[mapping["property_id"]] = mapping["percent"]
                for pid, pct in shares.items():
                    role = ("Rimborso" if self._it else "Reimbursement") if pid == mapping["property_id"] else ("Costo" if self._it else "Expense")
                    lines.append(f"- {role} · {props[pid]['name']} · {pct}%")
                if not shares:
                    lines.append("- Senza immobile" if self._it else "- No property")
        if self._secret is None:
            access = "Accesso salvato invariato" if self._it else "Saved access unchanged"
        elif self._secret.get("refresh_token"):
            access = "Rinnovo automatico" if self._it else "Automatic renewal"
        else:
            access = "Accesso temporaneo senza rinnovo" if self._it else "Temporary access without renewal"
        return self.async_show_form(step_id="edison_confirm", errors=errors,
            description_placeholders={"supplies": "\n".join(lines),
                                      "start": date.fromisoformat(self._source["start"]).strftime("%d/%m/%Y") if self._it else self._source["start"],
                                      "access": access, "account": self._source["name"]},
            data_schema=vol.Schema({vol.Required("confirm", default=False): bool}))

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
        options=["connections", "new_property_supply", "finish_property"]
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
        options = []
        for sid, supply in supplies.items():
            if supply.get("provider") == "unconfigured" and not supply["active"]:
                continue
            name = supply["name"]
            contract = supply.get("contract_id")
            if contract:
                suffix = "…" + contract[-4:]
                name = name.replace(contract, suffix) if contract in name else f"{name} · {suffix}"
            if not supply["active"]:
                name += " · Disattivata" if self._it else " · Disabled"
            options.append({"value": sid, "label": name})
        if not options:
            return await self.async_step_add_supply()
        return self.async_show_form(step_id='choose_supply', data_schema=vol.Schema({
            vol.Required('supply_id'): selector.SelectSelector(selector.SelectSelectorConfig(options=options)),
        }))

    async def async_step_edit_supply(self, user_input=None):
        return await self._supply_form('edit_supply', user_input, self._supply_id)

    async def _supply_form(self, step, user_input, sid):
        aqp = step in ("aqp_add", "aqp_details")
        previous = self.coordinator.db["supplies"].get(sid, {})
        if aqp and sid and (previous.get("provider") != "aqp" or previous.get("utility") != "water"):
            return self.async_abort(reason="aqp_no_supply")
        homes = [k for k,v in self.coordinator.db["properties"].items() if v["active"]]
        simple = not sid and len(homes) == 1
        if simple and user_input is not None:
            user_input = dict(user_input, property_id="", percent="0", others=homes)
        if aqp and user_input is not None:
            user_input = dict(user_input, provider="aqp", utility="water")
        defaults = user_input if user_input is not None else dict(previous)
        if step == "aqp_add" and user_input is None:
            defaults.update(name="AQP · Acqua" if self._it else "AQP · Water", active=True)
        if step=='new_property_supply' and user_input is None:
            defaults['property_id']=self._new_property_id
        errors = {}
        if user_input is not None:
            try:
                old = previous.get("shared_properties", {})
                from .supplies import percentage
                pct = percentage(str(user_input["percent"]).strip().removesuffix("%").strip().replace(",", "."))
                if (old and set(user_input.get("others", [])) == set(old)
                        and pct == previous["percent"] and user_input.get("property_id", "") == previous.get("property_id")
                        and sum(map(Decimal, old.values())) + Decimal(pct) == 100):
                    links = old
                else:
                    try:
                        pct, links = self._split(user_input)
                    except ValueError:
                        errors["base"] = "invalid_split"
                        raise
                values = dict(user_input, percent=pct, shared_properties=links)
                await self.coordinator.save_supply(values, sid)
            except (ValueError, KeyError):
                errors.setdefault('base', 'invalid_supply')
            else:
                if step == "aqp_add" and getattr(self, "_skip_intro", False):
                    return await self.async_step_first_water()
                return self.async_create_entry(title='', data=dict(self.config_entry.options))
        properties=[{'value':'','label':'—'}]+[{'value':pid,'label':p['name']+(' [inactive]' if not p['active'] else '')} for pid,p in self.coordinator.db['properties'].items()]
        fields = {
            vol.Required('name', default=defaults.get('name','')): str,
            vol.Required('provider', default=defaults.get('provider','windtre')): selector.SelectSelector(
                selector.SelectSelectorConfig(options=[{"value": k, "label": v} for k,v in (
                    ("windtre","WINDTRE"),("edison","Edison"),("aqp","Acquedotto Pugliese"))],custom_value=True)),
            vol.Required('utility',default=canonical_utility(defaults.get('utility','electricity'))):selector.SelectSelector(selector.SelectSelectorConfig(options=list(TYPES),custom_value=True,translation_key='utility_type')),
            vol.Optional('comment',default=defaults.get('comment','')):str,
            vol.Optional('contract_id', default=defaults.get('contract_id','')): str,
            vol.Optional('property_id',default=defaults.get('property_id','')):selector.SelectSelector(selector.SelectSelectorConfig(options=properties)),
            **self._extra_properties(defaults),
            vol.Optional('assign_history',default=False):bool,
            vol.Required('percent', default=defaults.get('percent','0.00')): str,
            vol.Required('active', default=defaults.get('active',True)): bool,
        }
        if simple:
            fields = {k:v for k,v in fields.items() if k.schema not in ("property_id","others","percent","assign_history")}
        if aqp:
            fields = {key: value for key, value in fields.items() if key.schema not in ("provider", "utility")}
        return self.async_show_form(step_id=step, data_schema=vol.Schema(fields), errors=errors)
