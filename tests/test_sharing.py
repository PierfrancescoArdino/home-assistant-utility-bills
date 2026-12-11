from copy import deepcopy
from test_core import SUBJECT,BODY
import pytest
from utility_bills.parsers import windtre
from utility_bills.ledger import ingest, totals, review, reimburse
from utility_bills.registry import invoice_identity
from utility_bills.supplies import save_supply, allocate_new, change_allocation
from utility_bills.sharing import migrate_032, validate_links, apply_links, canonical_utility
from utility_bills.management import query

def registry():
    return dict(invoices={},removed={},supplies={},seen=[],errors={},
                properties={'tenant':{'name':'Rental','active':True},'owner':{'name':'Home','active':True}})

def supply(**kwargs):
    return dict(name='Shared supply',provider='windtre',utility='electricity',
        contract_id='IT000E00000001',property_id='tenant',percent='50',active=True,
        shared_properties={'owner':'50'},comment='Common electricity')|kwargs

def invoice(**kwargs):
    return windtre(SUBJECT,BODY)|{'contract_id':'IT000E00000001','amount_cents':10001}|kwargs

def add(db,rec):
    alloc=allocate_new(rec,db['supplies'])
    ingest(db['invoices'],rec,alloc['percent'])
    row=db['invoices'][next(reversed(db['invoices']))];row.update(alloc)
    return row

def test_shared_invoice_counted_once_and_odd_cent():
    db=registry();save_supply(db,supply())
    row=add(db,invoice())
    assert row['share_cents']==5001
    assert row['shared_costs']['owner']['cost_cents']==5000
    review(db['invoices'],row['key'],'approved')
    reimburse(db['invoices'],row['key'],123)
    a=query(db,property_id='tenant');b=query(db,property_id='owner');g=query(db)
    assert a['total']==b['total']==g['total']==1
    assert a['totals']['outstanding']==4878 and b['totals']['outstanding']==0
    assert a['totals']['reimbursed']==123 and b['totals']['reimbursed']==0
    assert a['totals']['cost_cents']+b['totals']['cost_cents']==g['totals']['cost_cents']==10001
    assert b['items'][0]['view_cost_only'] and b['items'][0]['view_percent']=='50.00'
    assert g['totals']['outstanding']==4878

def test_overallocation_rejected_and_history_unchanged():
    db=registry();sid=save_supply(db,supply())
    row=add(db,invoice())
    before=deepcopy(row)
    with pytest.raises(ValueError):save_supply(db,supply(percent='60'),sid)
    save_supply(db,supply(percent='30',shared_properties={'owner':'70'}),sid)
    assert row==before
    with pytest.raises(ValueError):change_allocation(db,row['key'],percent='60')
    assert row==before

def test_explicit_historical_link_preserves_payment():
    db=registry();save_supply(db,supply(shared_properties={}))
    row=add(db,invoice());review(db['invoices'],row['key'],'approved')
    reimburse(db['invoices'],row['key'],100)
    before=totals(db['invoices'])
    apply_links(row,{'owner':'50'},db['properties'])
    assert totals(db['invoices'])==before
    assert query(db,property_id='owner')['totals']['cost_cents']==5000

def test_legacy_condo_type_migration_preserves_keys():
    db=registry();rec=invoice(provider='edison',utility='condominium')
    ingest(db['invoices'],rec,50)
    key=next(iter(db['invoices']))
    db['supplies']['s']=supply(provider='edison',utility='condominium',shared_properties={})
    out=migrate_032(db)
    assert out['supplies']['s']['utility']=='electricity'
    assert out['invoices'][key]['utility']=='condominium'
    assert invoice_identity(out,rec|{'utility':'electricity'})[0]==key
    assert totals(out['invoices'])==totals(db['invoices'])
    assert migrate_032(out)==out
    assert canonical_utility('condominium')=='electricity'

def test_negative_credit_and_own_only():
    db=registry()
    save_supply(db,supply(property_id='',percent='0',shared_properties={'owner':'100'}))
    row=add(db,invoice(amount_cents=-101))
    assert row['share_cents']==0 and row['shared_costs']['owner']['cost_cents']==-101
    pending = query(db, property_id='owner')['totals']
    assert (pending['cost_cents'], pending['pending_cost']) == (0, -101)
    review(db['invoices'], row['key'], 'approved')
    assert query(db, property_id='owner')['totals']['cost_cents'] == -101
    assert query(db,property_id='unassigned')['total']==0

def test_unknown_property_and_duplicate_primary():
    props=registry()['properties']
    for links in ({'tenant':'10'},{'missing':'10'},{'owner':'51'}):
        with pytest.raises(ValueError): validate_links('tenant','50',links,props)

def test_rounding_full_allocation_and_historical_immutability():
    db=registry()
    db['properties']['third']={'name':'Third','active':True}
    save_supply(db,supply(percent='33.33',shared_properties={'owner':'33.33','third':'33.34'}))
    row=add(db,invoice(amount_cents=1))
    assert row['share_cents']+sum(x['cost_cents'] for x in row['shared_costs'].values())==1
    db=registry();db['properties']['third']={'name':'Third','active':True}
    save_supply(db,supply(percent='33.33',shared_properties={'owner':'33.33'}))
    row=add(db,invoice(amount_cents=2))
    original=deepcopy(row['shared_costs']['owner'])
    apply_links(row,{'owner':'33.33','third':'33.34'},db['properties'])
    assert row['shared_costs']['owner']==original
    assert row['share_cents']+sum(x['cost_cents'] for x in row['shared_costs'].values())==2
