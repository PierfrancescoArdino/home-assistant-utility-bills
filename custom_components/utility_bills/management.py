"""Invoice lifecycle, payment audit, and manual-entry validation (pure Python)."""
from copy import deepcopy
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import re
from .ledger import review, reimburse, totals
from .supplies import change_allocation, normalize_contract, percentage, allocate_new
from .sharing import belongs, project, canonical_utility, expense_snapshot

def migrate_management(db):
    result = deepcopy(db)
    result.setdefault('removed', {})
    for row in [*result['invoices'].values(), *result['removed'].values()]:
        row.setdefault('archived', False)
        row.setdefault('revision', 0)
        row.setdefault('audit', [])
        row.setdefault('payments', [])
        if row['reimbursed_cents'] and not row['payments']:
            row['payments'].append({'date':None, 'delta_cents':row['reimbursed_cents'],
                                    'kind':'legacy_balance'})
    return result

def money(value):
    try:
        n = Decimal(str(value).replace(',', '.'))
        if not n.is_finite() or abs(n)>Decimal('1000000') or n != n.quantize(Decimal('.01')):
            raise ValueError('Enter an amount with at most two decimal places')
        return int(n * 100)
    except (InvalidOperation, TypeError) as exc:
        raise ValueError('Invalid amount') from exc

def event(row, operation, actor, detail=None):
    row.setdefault('audit', []).append({
        'at':datetime.now(timezone.utc).isoformat(), 'operation':operation,
        'actor':actor or 'system', 'detail':detail or {},
    })
    row['revision'] = row.get('revision',0) + 1

def apply(db, key, operation, data, actor=None, expected=None):
    """Apply a single operation to a working copy; callers persist atomically."""
    rows = db['removed'] if operation == 'restore' else db['invoices']
    row = rows[key]
    if expected is not None and row.get('revision',0) != expected:
        raise ValueError('Invoice changed; refresh and try again')
    if operation == 'restore':
        if key in db['invoices']:
            raise ValueError('Invoice already exists')
        db['invoices'][key] = rows.pop(key)
    elif operation == 'remove':
        if data.get('confirm') is not True:
            raise ValueError('Explicit removal confirmation required')
        if row['reimbursed_cents']:
            raise ValueError('Correct the reimbursement balance before removal; archive instead')
        db['removed'][key] = rows.pop(key)
    elif operation == 'archive':
        if row['status'] == 'review':
            raise ValueError('Review the invoice before archiving')
        row['archived'] = True
    elif operation == 'unarchive':
        row['archived'] = False
    elif row.get('archived'):
        raise ValueError('Restore the invoice from archive before editing')
    elif operation == 'review':
        before = row['status']
        review(db['invoices'],key,data['decision'])
        data = {'from':before,'to':row['status']}
    elif operation == 'payment':
        day = date.fromisoformat(data['date']).isoformat()
        if day > date.today().isoformat():
            raise ValueError('Payment date cannot be in the future')
        previous = row['reimbursed_cents']
        amount = data['amount_cents']
        if type(amount) is not int:
            raise ValueError('Amount must be integer cents')
        reimburse(db['invoices'],key,amount)
        delta = amount-previous
        if not delta:
            return
        note = str(data.get('note','')).strip()
        if len(note)>300:
            raise ValueError('Note too long')
        if delta < 0 and not note:
            raise ValueError('Explain the payment correction')
        row.setdefault('payments',[]).append({'date':day,'delta_cents':delta,
            'kind':'payment' if delta>0 else 'correction','note':note})
        data = {'date':day,'delta_cents':delta,'note':note}
    elif operation == 'allocation':
        before = {k:row.get(k) for k in ('supply_id','percent','share_cents','property_id')}
        change_allocation(db,key,**data)
        data = {'before':before,'after':{k:row.get(k) for k in before}}
    else:
        raise ValueError('Unsupported operation')
    event(row,operation,actor,data)

def manual_record(data, supplies):
    """A user transcribes a bill; no unsupported PDF is interpreted automatically."""
    number = str(data['number']).strip()
    if not re.fullmatch(r'[A-Za-z0-9._/-]{1,100}',number):
        raise ValueError('Invalid invoice number')
    provider = str(data['provider']).strip().lower()
    utility = canonical_utility(str(data['utility']).strip().lower())
    if not all(re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,39}',v) for v in (provider,utility)):
        raise ValueError('Invalid provider or utility code')
    record = dict(provider=provider, utility=utility, number=number,
                  contract_id=normalize_contract(data.get('contract_id')),
                  amount_cents=money(data['amount']), source='manual')
    for key in ('issued','due','period_start','period_end'):
        record[key] = date.fromisoformat(data[key]).isoformat()
    if record['period_start']>record['period_end']:
        raise ValueError('Invalid billing period')
    allocation=allocate_new(record,supplies)
    if data.get('percent') not in ('',None):
        from .parsers import share_cents
        percent=percentage(data['percent'])
        links={pid:s['percent'] for pid,s in allocation.get('shared_costs',{}).items()}
        from .sharing import validate_links
        if sum((Decimal(v) for v in links.values()),Decimal(0))+Decimal(percent)>100:
            raise ValueError('Combined property shares must not exceed 100%')
        allocation.update(percent=percent,share_cents=share_cents(record['amount_cents'],percent),
                          allocation_source='override')
        allocation['shared_costs']=expense_snapshot({**record,**allocation},links)
    return record, allocation

def query(db, *, status='active', supply='', year='', search='', property_id='', offset=0, limit=20):
    from .registry import public_sources
    def in_property(row):
        return belongs(row,property_id)
    rows = db['removed'].values() if status=='removed' else db['invoices'].values()
    search = search.casefold().strip()
    matches=[]
    for row in rows:
        if not in_property(row):
            continue
        if status=='archive' and not row.get('archived'):
            continue
        if status not in ('archive','removed','all') and row.get('archived'):
            continue
        if status in ('review','approved','excluded') and row['status']!=status:
            continue
        if supply and row.get('supply_id')!=supply:
            continue
        if year and not row['issued'].startswith(year+'-'):
            continue
        supply_info=db['supplies'].get(row.get('supply_id'),{})
        name=' '.join((supply_info.get('name',''),supply_info.get('comment',''),canonical_utility(row['utility'])))
        if search and search not in ' '.join(str(row.get(k,'')) for k in
            ('number','provider','utility','issued','period_start','period_end')).casefold() and search not in name.casefold():
            continue
        matches.append(row)
    matches.sort(key=lambda r:(r['issued'],r['key']),reverse=True)
    records=[]
    for row in matches[offset:offset+limit]:
        item={k:deepcopy(v) for k,v in row.items() if k not in ('document','contract_id','audit','payments','pdf_sha256','source_refs')}
        item=project(item,property_id)
        item['utility']=canonical_utility(item['utility'])
        item['has_pdf']=bool(row.get('document'))
        item['source_count']=len({ref['source_id'] for ref in row.get('source_refs',[])})
        records.append(item)
    scoped={k:project(r,property_id) for k,r in db['invoices'].items() if in_property(r)}
    summary=totals(scoped)
    summary['cost_cents']=sum(r['view_cost_cents'] for r in scoped.values() if r['status']!='excluded')
    return {'items':records,'total':len(matches),'totals':summary,
            'properties':[p|{'id':pid} for pid,p in db.get('properties',{}).items()],
            'sources':public_sources(db),
            'supplies':[{k:v for k,v in s.items() if k!='contract_id'}|{'id':sid,'property':db.get('properties',{}).get(s.get('property_id'),{}).get('name',s.get('property',''))}
                        for sid,s in db['supplies'].items()],
            'errors':len(db['errors'])}
