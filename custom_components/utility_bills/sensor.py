from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .ledger import totals

SENSORS = {'outstanding':'Outstanding','review':'Pending review','reimbursed':'Reimbursed','count':'Invoice count','review_count':'Review count','errors':'Import errors','unassigned_count':'Unassigned invoices','supply_count':'Supplies','property_count':'Properties','source_count':'Mailbox sources','source_errors':'Mailbox errors'}

async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(BillsSensor(entry.runtime_data,entry.entry_id,key,label) for key,label in SENSORS.items())

class BillsSensor(CoordinatorEntity,SensorEntity):
    _attr_has_entity_name = True
    def __init__(self, coordinator, entry_id, key, label):
        super().__init__(coordinator)
        self.key=key
        self._attr_name=label
        self._attr_unique_id=f'{entry_id}_{key}'
        self._attr_device_info={'identifiers':{('utility_bills',entry_id)},'name':'Utility Bills','manufacturer':'Utility Bills'}
        if key in ('outstanding','review','reimbursed'):
            self._attr_device_class=SensorDeviceClass.MONETARY
            self._attr_native_unit_of_measurement='EUR'
            self._attr_suggested_display_precision=2

    @property
    def native_value(self):
        data=self.coordinator.data
        if self.key=='errors':
            return data['errors']
        if self.key == 'unassigned_count':
            return sum(r.get('percent') is None and r['status']=='review' for r in data['invoices'].values())
        if self.key == 'supply_count':
            return len(data['supplies'])
        if self.key == 'property_count':
            return len(data['properties'])
        if self.key == 'source_count':
            return len(data['sources'])
        if self.key == 'source_errors':
            return sum(s['active'] and s['health']['state']=='error' for s in data['sources'])
        value=totals(data['invoices'])[self.key]
        return value/100 if self.key in ('outstanding','review','reimbursed') else value

    @property
    def extra_state_attributes(self):
        if self.key == 'source_count':
            return {'sources':self.coordinator.data['sources']}
        if self.key == 'property_count':
            return {'properties':[v|{'id':k} for k,v in self.coordinator.data['properties'].items()]}
        if self.key == 'supply_count':
            return {'supplies': [{'id':sid, 'name':s['name'], 'provider':s['provider'],
                    'utility':s['utility'], 'active':s['active'], 'percent':s['percent']}
                    for sid,s in self.coordinator.data['supplies'].items()]}
        if self.key!='count':
            return None
        records=sorted(self.coordinator.data['invoices'].values(),key=lambda x:x['issued'],reverse=True)
        return {'import_since': self.coordinator.data['start_date'], 'mailbox_label': self.coordinator.data['folder'], 'recent_invoices':[{k:v for k,v in r.items() if k not in ('document','contract_id','audit','payments','source_refs','pdf_sha256')} for r in records[:25]]}
