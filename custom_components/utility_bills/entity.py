"""Common stable device identities and dynamic entity discovery."""
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.core import callback
from .profile import enabled


def display_name(obj, scope, italian):
    name = obj["name"]
    if scope == "supply":
        provider = obj["provider"]
        kind = obj["utility"]
        if name == f"{provider.upper()} {kind}" or (provider == "edison" and
                obj.get("contract_id") and obj["contract_id"] in name):
            types = {"electricity": "Luce" if italian else "Electricity",
                     "gas": "Gas", "water": "Acqua" if italian else "Water"}
            return ("Edison" if provider == "edison" else provider.upper()) + " · " + types.get(kind, kind)
    if scope == "source":
        if name == "Primary mailbox":
            return "Email · Principale" if italian else "Email · Primary"
        if obj.get("kind") == "portal":
            return ("Portale · " if italian else "Portal · ") + ("MyAQP" if obj["id"] == "aqp_native" else name)
    return name


DOMAIN='utility_bills'
REGISTRY={'property':'properties','supply':'supplies','source':'sources'}
class BillsEntity(CoordinatorEntity):
    _attr_has_entity_name=True
    def __init__(self, coordinator, entry_id, scope, object_id, key):
        super().__init__(coordinator)
        self.scope=scope
        self.object_id=object_id
        self.key=key
        self._entry_id=entry_id
        if coordinator.config.get("compact", True):
            self._attr_entity_registry_enabled_default = enabled(coordinator.data, scope, object_id, key)
        # The original global sensor unique IDs are unchanged.
        self._attr_unique_id=f'{entry_id}_{key}' if scope=='global' else f'{entry_id}_{scope}_{object_id}_{key}'

    @property
    def device_info(self):
        if self.scope=='global':
            return DeviceInfo(identifiers={(DOMAIN,self._entry_id)},name='Utility Bills',
                              manufacturer='Utility Bills',entry_type=DeviceEntryType.SERVICE)
        data=self.coordinator.data
        if self.scope=='source':
            obj=next(s for s in data['sources'] if s['id']==self.object_id)
        else:
            obj=data[REGISTRY[self.scope]][self.object_id]
        return DeviceInfo(identifiers={(DOMAIN,f'{self._entry_id}_{self.scope}_{self.object_id}')},
                          name=display_name(obj,self.scope,self.coordinator.hass.config.language.startswith('it')),manufacturer='Utility Bills',
                          model={'property':'Property','supply':'Supply','source':'Document source'}[self.scope],
                          via_device=(DOMAIN,self._entry_id),entry_type=DeviceEntryType.SERVICE)

    @property
    def metric(self):
        metrics=self.coordinator.data['metrics'][self.scope]
        return metrics if self.scope=='global' else metrics.get(self.object_id,{})

def discover(entry,async_add_entities,factory):
    """Add newly configured devices without depending on an options reload."""
    coordinator=entry.runtime_data
    known=set()
    @callback
    def update():
        scopes=[('global','')]
        data=coordinator.data
        for scope,key in REGISTRY.items():
            items=data[key]
            ids=[s['id'] for s in items] if scope=='source' else list(items)
            scopes.extend((scope,i) for i in ids)
        new=[]
        for scope,object_id in scopes:
            if (scope,object_id) not in known:
                known.add((scope,object_id))
                new.extend(factory(coordinator,entry.entry_id,scope,object_id))
        if new:
            async_add_entities(new)
    update()
    entry.async_on_unload(coordinator.async_add_listener(update))
