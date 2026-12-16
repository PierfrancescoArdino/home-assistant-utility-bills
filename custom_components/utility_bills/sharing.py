"""Shared expense allocations. One recoverable share; additional properties are own costs."""
from copy import deepcopy
from decimal import Decimal, ROUND_FLOOR
from .allocations import share_cents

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
    """Preserve recoverable cents and apportion secondary cents deterministically."""
    primary=row.get('percent')
    if primary is None or not links:
        return {}
    total=row['amount_cents']
    remaining=max(0,abs(total)-abs(row['share_cents']))
    percent=sum((Decimal(v) for v in links.values()),Decimal(0))
    target=remaining if Decimal(str(primary))+percent==100 else min(remaining,abs(share_cents(total,percent)))
    quotas={pid:Decimal(abs(total))*Decimal(pct)/100 for pid,pct in links.items()}
    allocated={pid:int(q.to_integral_value(rounding=ROUND_FLOOR)) for pid,q in quotas.items()}
    residue=target-sum(allocated.values())
    order=sorted(quotas,key=lambda pid:(-(quotas[pid]-allocated[pid]),pid))
    for pid in order:
        if residue<=0:
            break
        allocated[pid]+=1
        residue-=1
    # Guard against legacy rounded shares which exceed their exact fraction.
    if residue<0:
        for pid in reversed(order):
            reduction=min(allocated[pid],-residue)
            allocated[pid]-=reduction
            residue+=reduction
            if residue==0:
                break
    sign=-1 if total<0 else 1
    return {pid:{'percent':pct,'cost_cents':sign*allocated[pid]} for pid,pct in links.items()}

def apply_links(row, links, properties):
    """Historical additions never recalculate previously saved expense cents."""
    links=validate_links(row.get('property_id',''),row.get('percent'),links,properties)
    previous=deepcopy(row.get('shared_costs',{}))
    if any(pid not in links or Decimal(v['percent'])!=Decimal(links[pid]) for pid,v in previous.items()):
        raise ValueError('Historical expense shares cannot be changed through this operation')
    pending={pid:pct for pid,pct in links.items() if pid not in previous}
    if not pending or row.get('percent') is None:
        return
    total=row['amount_cents']
    remaining=max(0,abs(total)-abs(row['share_cents'])-sum(abs(v['cost_cents']) for v in previous.values()))
    total_percent=Decimal(str(row['percent']))+sum((Decimal(v) for v in links.values()),Decimal(0))
    sign=-1 if total<0 else 1
    for i,(pid,pct) in enumerate(sorted(pending.items())):
        cost=remaining if total_percent==100 and i==len(pending)-1 else min(remaining,abs(share_cents(total,pct)))
        previous[pid]={'percent':pct,'cost_cents':sign*cost}
        remaining-=cost
    row['shared_costs']=previous

def belongs(row,pid):
    if "allocations" in row and pid:
        return pid in row["allocations"]
    if not pid:
        return True
    if pid=='unassigned':
        return not row.get('property_id') and not row.get('shared_costs')
    return row.get('property_id')==pid or pid in row.get('shared_costs',{})

def project(row,pid):
    """Property view carries cost and a separate recoverable balance."""
    result=dict(row)
    if "allocations" in row and pid in row["allocations"]:
        line = row["allocations"][pid]
        result.update(view_cost_cents=line["cost_cents"], share_cents=line["recoverable_cents"],
                      reimbursed_cents=line["received_cents"], view_cost_only=not line["recoverable_cents"],
                      view_percent=None, view_property_id=pid)
        return result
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

def split_properties(primary, raw, others, properties):
    """Allocate hundredths of a percent, including any rounding remainder."""
    from .supplies import percentage
    percent = percentage(str(raw).strip().removesuffix("%").strip().replace(",", "."))
    units = int(Decimal(percent) * 100)
    if (len(set(others)) != len(others) or primary in others or
            any(not properties.get(p, {}).get("active") for p in others)):
        raise ValueError("distinct active properties required")
    if units and primary not in properties:
        raise ValueError("missing reimbursement property")
    if not others:
        if units not in (0, 10000):
            raise ValueError("missing remainder")
        return percent, {}
    if 10000 - units < len(others):
        raise ValueError("empty share")
    base, extra = divmod(10000 - units, len(others))
    return percent, {pid: percentage(Decimal(base + (i < extra)) / 100)
                     for i, pid in enumerate(sorted(others))}
