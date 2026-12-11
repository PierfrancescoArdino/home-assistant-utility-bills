from datetime import date, datetime
from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.const import EntityCategory
from .entity import BillsEntity, discover
from .metrics import SOURCE_FAILURES

GLOBAL={'outstanding':'Outstanding','review':'Pending review','reimbursed':'Reimbursed',
        'count':'Invoice count','review_count':'Review count','errors':'Import errors',
        'unassigned_count':'Unassigned invoices','supply_count':'Supplies',
        'property_count':'Properties','source_count':'Import sources','source_errors':'Source errors',
        'last_sync':'Last synchronization','cost':'Allocated expense','managed_cost':'Managed properties expense','pending_cost':'Expense pending approval'}
PROPERTY={'cost':'Allocated expense','outstanding':'Outstanding','review':'Pending review',
          'reimbursed':'Reimbursed','count':'Invoice count','review_count':'Review count',
          'pending_cost':'Expense pending approval','month_cost':'Current month expense','year_cost':'Current year expense','next_due':'Next invoice due'}
SUPPLY={'latest_amount':'Latest invoice amount','latest_issued':'Latest invoice date',
        'latest_due':'Latest invoice due','year_cost':'Current year expense','count':'Invoice count'}
SOURCE={'processed':'Processed documents','errors':'Import errors','last_success':'Last successful synchronization'}
MONEY={'outstanding','review','reimbursed','cost','month_cost','year_cost','latest_amount','managed_cost','pending_cost'}
DATES={'latest_issued','latest_due','next_due'}
DIAGNOSTIC={'errors','unassigned_count','supply_count','property_count','source_count','source_errors','last_sync'}
async def async_setup_entry(hass,entry,async_add_entities):
    discover(entry,async_add_entities,lambda c,e,s,i:[BillsSensor(c,e,s,i,k,n)
             for k,n in {'global':GLOBAL,'property':PROPERTY,'supply':SUPPLY,'source':SOURCE}[s].items()])

class BillsSensor(BillsEntity,SensorEntity):
    def __init__(self,coordinator,entry_id,scope,object_id,key,label):
        super().__init__(coordinator,entry_id,scope,object_id,key)
        self._attr_translation_key=key
        # Existing registry IDs and global names remain compatible.
        if scope=='global' and key in GLOBAL:
            self._attr_name=label
        if key in MONEY:
            self._attr_device_class=SensorDeviceClass.MONETARY
            self._attr_native_unit_of_measurement='EUR'
            self._attr_suggested_display_precision=2
        elif key in DATES:
            self._attr_device_class=SensorDeviceClass.DATE
        elif key in ('last_sync','last_success'):
            self._attr_device_class=SensorDeviceClass.TIMESTAMP
        if scope=='source' or (scope=='global' and key in DIAGNOSTIC):
            self._attr_entity_category=EntityCategory.DIAGNOSTIC
        if scope=='property' and key in ('month_cost','year_cost','next_due'):
            self._attr_entity_registry_enabled_default=False

    @property
    def native_value(self):
        data=self.coordinator.data
        key=self.key
        if self.scope=='global':
            counts={'errors':data['errors'],'unassigned_count':sum(r.get('percent') is None and r['status']=='review' for r in data['invoices'].values()),
                    'supply_count':len(data['supplies']),'property_count':len(data['properties']),
                    'source_count':len(data['sources']),'source_errors':sum(s['active'] and s['health']['state'] in SOURCE_FAILURES for s in data['sources']),
                    'last_sync':data.get('last_sync')}
            value=counts[key] if key in counts else self.metric.get(key)
        else:
            value=self.metric.get(key)
        if value is None:
            return None
        if key in MONEY:
            return value/100
        if key in DATES:
            return date.fromisoformat(value)
        if key in ('last_sync','last_success'):
            return datetime.fromisoformat(value)
        return value

    @property
    def extra_state_attributes(self):
        data=self.coordinator.data
        if self.scope=='supply' and self.key=='count':
            s=data['supplies'][self.object_id]
            return {'automatic_matching':s['active'],'utility':s['utility'],'property_id':s.get('property_id',''),
                    'recoverable_percent':s['percent'],'shared_properties':s.get('shared_properties',{})}
        if self.scope!='global':
            return None
        if self.key=='source_count':
            return {'sources':data['sources']}
        if self.key=='property_count':
            return {'properties':[v|{'id':k} for k,v in data['properties'].items()]}
        if self.key=='supply_count':
            return {'supplies':[{'id':sid,'name':s['name'],'provider':s['provider'],'utility':s['utility'],
                                 'active':s['active'],'percent':s['percent']} for sid,s in data['supplies'].items()]}
        if self.key=='count':
            # Legacy metadata remains, but private invoice details belong in the admin API.
            return {'import_since':data['start_date'],'mailbox_label':data['folder']}
        return None
