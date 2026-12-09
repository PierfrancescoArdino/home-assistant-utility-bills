from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from .entity import BillsEntity, discover

async def async_setup_entry(hass,entry,async_add_entities):
    discover(entry,async_add_entities,lambda c,e,s,i:
             [BillsButton(c,e,s,i,k) for k in ('sync','retry_failed')] if s in ('global','source') else [])

class BillsButton(BillsEntity,ButtonEntity):
    _attr_entity_category=EntityCategory.CONFIG
    def __init__(self,c,e,s,i,key):
        super().__init__(c,e,s,i,key)
        self._attr_translation_key=key
    @property
    def available(self):
        return super().available and (self.scope=='global' or any(
            s['id']==self.object_id and s['active'] for s in self.coordinator.data['sources']))
    async def async_press(self):
        # Reuse the same admin-authorized actions as the card.
        await self.hass.services.async_call('utility_bills',self.key,
            {'source_id':self.object_id} if self.scope=='source' else {},
            blocking=True,context=self._context)
