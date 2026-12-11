from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass
from homeassistant.const import EntityCategory
from .entity import BillsEntity, discover
from .metrics import SOURCE_FAILURES

async def async_setup_entry(hass,entry,async_add_entities):
    discover(entry,async_add_entities,lambda c,e,s,i:
             [BillsBinary(c,e,s,i,'problem')] if s=='global' else
             [BillsBinary(c,e,s,i,'connected')] if s=='source' else [])

class BillsBinary(BillsEntity,BinarySensorEntity):
    _attr_entity_category=EntityCategory.DIAGNOSTIC
    def __init__(self,c,e,s,i,key):
        super().__init__(c,e,s,i,key)
        self._attr_translation_key=key
        self._attr_device_class=BinarySensorDeviceClass.PROBLEM if s=='global' else BinarySensorDeviceClass.CONNECTIVITY
    @property
    def is_on(self):
        if self.scope=='global':
            d=self.coordinator.data
            return bool(d['errors'] or any(s['active'] and s['health']['state'] in SOURCE_FAILURES for s in d['sources']))
        return self.metric.get('connected')
    @property
    def available(self):
        if self.scope=='global':
            return super().available
        return super().available and any(s['id']==self.object_id and s['active'] for s in self.coordinator.data['sources'])
