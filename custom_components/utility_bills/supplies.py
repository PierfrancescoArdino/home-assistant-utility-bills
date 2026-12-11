"""User-defined supply registry and additive migration of the v0.1 ledger."""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import re
from uuid import uuid4

from .allocations import share_cents, for_period
from .sharing import canonical_utility, validate_links, expense_snapshot

# These names are only used to read the old v0.1 configuration.
LEGACY_TYPES = ('electricity', 'gas', 'water', 'condominium')


def normalize_contract(value):
    value = re.sub(r'\s+', '', str(value or '')).upper()
    if value and not re.fullmatch(r'[A-Z0-9._/-]{1,80}', value):
        raise ValueError('Invalid contract identifier')
    return value


def percentage(value):
    try:
        number = Decimal(str(value))
        if not number.is_finite() or not 0 <= number <= 100:
            raise ValueError('Invalid percentage')
        if number != number.quantize(Decimal('0.01')):
            raise ValueError('Use at most two decimal places')
        return format(number.quantize(Decimal('0.01')), 'f')
    except (InvalidOperation, TypeError) as exc:
        raise ValueError('Invalid percentage') from exc


def _slug(value):
    value = str(value).strip().lower()
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,39}', value):
        raise ValueError('Invalid provider or utility code')
    return value


def supply_key(row):
    return row['provider'], canonical_utility(row['utility']), normalize_contract(row.get('contract_id'))


def validate_supply(values):
    name = str(values['name']).strip()
    if not 1 <= len(name) <= 100:
        raise ValueError('Invalid name')
    provider = _slug(values['provider'])
    utility = canonical_utility(_slug(values['utility']))
    contract = normalize_contract(values.get('contract_id'))
    active = bool(values.get('active', False))
    if active and not contract:
        raise ValueError('An active supply requires an exact contract identifier')
    if contract:
        if utility == 'electricity' and not re.fullmatch(r'IT\d{3}E[A-Z0-9]{8,9}', contract):
            raise ValueError('Invalid Italian POD')
        if utility == 'gas' and not re.fullmatch(r'\d{14}', contract):
            raise ValueError('Invalid Italian PDR')
        if provider == 'aqp' and not re.fullmatch(r'\d{6,20}', contract):
            raise ValueError('Invalid AQP contract identifier')
    prop = str(values.get('property') or '').strip()
    if len(prop) > 100:
        raise ValueError('Invalid property name')
    comment=str(values.get('comment','')).strip()
    if len(comment)>250:
        raise ValueError('Comment too long')
    return dict(comment=comment, name=name, provider=provider, utility=utility, contract_id=contract,
                property=prop, property_id=str(values.get('property_id') or ''), percent=percentage(values['percent']), active=active)


def find_supply(supplies, record):
    key = supply_key(record)
    if not key[2]:
        return None
    matches = [sid for sid, s in supplies.items() if s['active'] and supply_key(s) == key]
    return matches[0] if len(matches) == 1 else None


def migrate_registry(db, legacy, identities):
    """Pure, idempotent additive migration. Never change existing money or status."""
    if 'supplies' in db:
        return deepcopy(db)
    updated = deepcopy(db)
    supplies = updated['supplies'] = {}
    groups = {}
    for key, row in updated['invoices'].items():
        contract = normalize_contract(identities.get(key))
        row['contract_id'] = contract
        row['allocation_source'] = 'legacy'
        row['supply_id'] = None
        row['allocation_revision'] = 0
        if not contract:
            continue
        identity = supply_key(row)
        if identity not in groups:
            sid = uuid4().hex
            groups[identity] = sid
            # A historical share is retained, but is not automatically reused
            # for a different contract. The proposed default must be confirmed.
            default = legacy.get(row['utility'], row['percent'])
            supplies[sid] = dict(name=f"{row['provider'].upper()} {row['utility']}",
                provider=row['provider'], utility=row['utility'], contract_id=contract,
                property='', percent=percentage(default), active=False)
        row['supply_id'] = groups[identity]
    # Preserve unused old settings as inactive suggestions, not global fallbacks.
    for utility in LEGACY_TYPES:
        if utility not in legacy or any(s['utility'] == utility for s in supplies.values()):
            continue
        supplies[uuid4().hex] = dict(name=f"Legacy {utility}", provider='unconfigured',
            utility=utility, contract_id='', property='', percent=percentage(legacy[utility]), active=False)
    return updated


def allocate_new(record, supplies):
    sid = find_supply(supplies, record)
    if sid is None:
        return dict(percent=None, share_cents=0, supply_id=None, property_id='',
                    allocation_source='unassigned', allocation_revision=0)
    percent = supplies[sid]['percent']
    allocation=dict(percent=percent, share_cents=share_cents(record['amount_cents'], percent),
                supply_id=sid, property_id=supplies[sid].get('property_id',''), allocation_source='rule', allocation_revision=0)
    allocation['shared_costs']=expense_snapshot({**record,**allocation},supplies[sid].get('shared_properties',{}))
    allocation.update(for_period(record, supplies[sid].get('rules', [])))
    return allocation


def save_supply(db, values, sid=None):
    """Update a rule and allocate only previously unallocated review records."""
    row = validate_supply(values)
    registry = db['supplies']
    pid = row['property_id']
    if pid and pid not in db.get('properties',{}):
        raise ValueError('Unknown property')
    if 'properties' in db:
        row['property'] = db['properties'].get(pid,{}).get('name','')
    sid = sid or uuid4().hex
    row['shared_properties']=validate_links(pid,row['percent'],values.get('shared_properties',registry.get(sid,{}).get('shared_properties',{})),db.get('properties',{}))
    if row['active'] and any(k != sid and supply_key(s) == supply_key(row)
                             for k, s in registry.items()):
        raise ValueError('Duplicate active contract')
    previous = registry.get(sid)
    if previous and "rules" in previous:
        row["rules"] = previous["rules"]
    if previous and supply_key(previous) != supply_key(row):
        # A confirmed historical association is not rewritten into another contract.
        if any(r.get('supply_id') == sid for r in [*db['invoices'].values(), *db.get('removed',{}).values()]):
            raise ValueError('Create a new supply instead of changing its linked identity')
    registry[sid] = row
    if row['active']:
        for invoice in db['invoices'].values():
            if invoice['status'] == 'review' and invoice['percent'] is None:
                allocation = allocate_new(invoice, registry)
                if allocation['supply_id'] == sid:
                    allocation['allocation_revision'] = invoice.get('allocation_revision', 0) + 1
                    invoice.update(allocation)
    return sid


def change_allocation(db, key, *, supply_id=None, percent=None, apply_rule=False):
    row = db['invoices'][key]
    if row['status'] != 'review' or row['reimbursed_cents']:
        raise ValueError('Only unreimbursed review invoices may be reallocated')
    if "allocations" in row and (percent is not None or not apply_rule):
        raise ValueError("Edit the property allocation table for this invoice")
    if row.get("rule_conflict") and percent is not None:
        raise ValueError("Choose the allocation table for this billing period")
    if supply_id is None and percent is None:
        raise ValueError('Specify a supply or an explicit percentage')
    changes = {}
    if supply_id is not None:
        supply = db['supplies'][supply_id]
        if not supply['active']:
            raise ValueError('Supply is inactive')
        if (row['provider'], canonical_utility(row['utility'])) != (supply['provider'], canonical_utility(supply['utility'])):
            raise ValueError('Supply and invoice provider/type differ')
        if row.get('contract_id') and normalize_contract(row['contract_id']) != supply['contract_id']:
            raise ValueError('Supply and invoice contract differ')
        changes['supply_id'] = supply_id
        changes['property_id'] = supply.get('property_id','')
        if percent is None and (apply_rule or row['percent'] is None):
            percent = supply['percent']
            changes['allocation_source'] = 'rule'
    if percent is not None:
        percent = percentage(percent)
        changes.update(percent=percent, share_cents=share_cents(row['amount_cents'], percent),
                       allocation_source=changes.get('allocation_source','override'))
    if supply_id and db['supplies'][supply_id].get('rules') and (apply_rule or row.get('percent') is None):
        applied = for_period(row, db['supplies'][supply_id]['rules'])
        if applied:
            _clear_snapshot(row)
            row.update(applied, supply_id=supply_id, allocation_source='rule', allocation_revision=row.get('allocation_revision',0)+1)
            return
    changes['allocation_revision'] = row.get('allocation_revision',0) + 1
    candidate={**row,**changes}
    links={pid:s['percent'] for pid,s in row.get('shared_costs',{}).items()}
    if supply_id is not None:
        links=db['supplies'][supply_id].get('shared_properties',{})
    links=validate_links(candidate.get('property_id',''),candidate.get('percent'),links,db.get('properties',{}))
    changes['shared_costs']=expense_snapshot(candidate,links)
    _clear_snapshot(row)
    row.update(changes)


def _clear_snapshot(row):
    for key in ('allocations', 'applied_rule', 'rule_conflict', 'external_cents'):
        row.pop(key, None)
