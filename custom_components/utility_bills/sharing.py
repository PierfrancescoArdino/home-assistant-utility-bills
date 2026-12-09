"""Shared expense allocations. One recoverable share; additional properties are own costs."""
from copy import deepcopy
from decimal import Decimal
from .parsers import share_cents

TYPES=('electricity','gas','water','phone')
def canonical_utility(value):
    return {'condominium':'electricity','telephone':'phone','telephony':'phone'}.get(value,value)

def validate_links(primary, percent, links, properties):
    from .supplies import percentage
    if not isinstance(links,dict):
        raise ValueError('Invalid shared property links')
    result={}
    for pid,value in links.items():
        if not pid or pid==primary or pid not in properties:
            raise ValueError('Choose a different existing property')
        result[pid]=percentage(value)
    if Decimal(str(percent or 0))+sum((Decimal(v) for v in result.values()),Decimal(0))>100:
        raise ValueError('Combined property shares must not exceed 100%')
    return result

def expense_snapshot(row, links):
    """Preserve recoverable cents; distribute rounding residue to the last shares.
    A secondary expense never becomes an additional tenant debt.
    """
    primary=row.get('percent')
    if primary is None:
        return {}
    total=row['amount_cents']
    remaining=abs(total)-abs(row['share_cents'])
    result={}
    for pid,pct in sorted(links.items()):
        cents=share_cents(total,pct)
        if abs(cents)>max(0,remaining):
            cents=(-1 if total<0 else 1)*max(0,remaining)
        remaining-=abs(cents)
        result[pid]={'percent':pct,'cost_cents':cents}
    return result

def apply_links(row, links, properties):
    links=validate_links(row.get('property_id',''),row.get('percent'),links,properties)
    row['shared_costs']=expense_snapshot(row,links)

def belongs(row,pid):
    if not pid:
        return True
    if pid=='unassigned':
        return not row.get('property_id') and not row.get('shared_costs')
    return row.get('property_id')==pid or pid in row.get('shared_costs',{})

def project(row,pid):
    """Property view carries cost and a separate recoverable balance."""
    result=dict(row)
    shares=row.get('shared_costs',{})
    if pid and pid!='unassigned' and pid in shares and row.get('property_id')!=pid:
        result.update(view_cost_cents=shares[pid]['cost_cents'],view_percent=shares[pid]['percent'],
                      view_cost_only=True,share_cents=0,reimbursed_cents=0)
    else:
        result.update(view_cost_cents=row['share_cents'] if pid else row['amount_cents'],
                      view_percent=row.get('percent'),view_cost_only=False)
    return result

def migrate_032(db):
    result=deepcopy(db)
    if result.get('sharing_version')==1:
        return result
    for s in result['supplies'].values():
        old=s['utility']
        s['utility']=canonical_utility(old)
        s.setdefault('comment','Condominium' if old=='condominium' else '')
        s.setdefault('shared_properties',{})
    for row in [*result['invoices'].values(),*result.get('removed',{}).values()]:
        row.setdefault('shared_costs',{})
    result['sharing_version']=1
    return result
