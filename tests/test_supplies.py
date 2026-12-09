from copy import deepcopy
from types import SimpleNamespace
import pytest
from test_core import SUBJECT, BODY
from utility_bills.parsers import windtre, extract_contract
from utility_bills.ledger import ingest, totals, review, reimburse
from utility_bills.supplies import (
    allocate_new, change_allocation, find_supply, migrate_registry,
    percentage, save_supply, validate_supply,
)

def supply(**changes):
    return dict(name='Sample supply', provider='windtre', utility='electricity',
                contract_id='IT000E00000001', property='Sample property',
                percent='50.25', active=True, **{}) | changes

def invoice(**changes):
    return windtre(SUBJECT,BODY) | {'contract_id':'IT000E00000001'} | changes

def empty():
    return dict(invoices={},seen=[],errors={},supplies={})

def add(db, rec):
    allocation=allocate_new(rec,db['supplies'])
    ingest(db['invoices'],rec,allocation['percent'])
    row=db['invoices'][next(reversed(db['invoices']))]
    row.update(allocation)
    return row

def test_multiple_supplies_same_provider():
    db=empty()
    a=save_supply(db,supply())
    b=save_supply(db,supply(name='Second',contract_id='IT000E00000002',percent='100'))
    assert find_supply(db['supplies'],invoice())==a
    assert find_supply(db['supplies'],invoice(contract_id='IT000E00000002'))==b
    assert find_supply(db['supplies'],invoice(contract_id='IT000E00000003')) is None
    with pytest.raises(ValueError): save_supply(db,supply(name='Duplicate'))

def test_unallocated_requires_explicit_share():
    db=empty()
    r=add(db,invoice())
    assert r['percent'] is None and r['share_cents']==0
    with pytest.raises(ValueError): review(db['invoices'],r['key'],'approved')
    change_allocation(db,r['key'],percent='50.25')
    assert r['share_cents']==5033 and r['allocation_source']=='override'
    review(db['invoices'],r['key'],'approved')
    with pytest.raises(ValueError): change_allocation(db,r['key'],percent=0)

def test_new_supply_applies_only_unallocated():
    db=empty()
    a=add(db,invoice())
    sid=save_supply(db,supply(percent='40'))
    assert a['percent']=='40.00'
    save_supply(db,supply(percent='90'),sid)
    assert a['percent']=='40.00'
    b=add(db,invoice(number='new'))
    assert b['percent']=='90.00'
    save_supply(db,supply(percent='90',active=False),sid)
    c=add(db,invoice(number='future'))
    assert c['percent'] is None

def test_preserve_legacy_migration():
    db=dict(invoices={},seen=['1:1','1:2'],errors={'1:2':'failure'})
    rec=invoice()
    ingest(db['invoices'],rec,100,'original.pdf')
    key=next(iter(db['invoices']))
    review(db['invoices'],key,'approved')
    reimburse(db['invoices'],key,123)
    before=deepcopy(db)
    updated=migrate_registry(db,{'electricity':100,'condominium':50},{key:rec['contract_id']})
    assert db==before
    assert totals(updated['invoices'])==totals(before['invoices'])
    assert updated['seen']==before['seen'] and updated['errors']==before['errors']
    assert all(updated['invoices'][key][k]==v for k,v in before['invoices'][key].items())
    assert updated['invoices'][key]['supply_id']
    assert len(updated['supplies'])==2
    assert not any(s['active'] for s in updated['supplies'].values())
    assert migrate_registry(updated,{}, {})==updated

def test_missing_identity_no_guessed_link():
    db=dict(invoices={},seen=[],errors={})
    rec=invoice(contract_id='')
    ingest(db['invoices'],rec,100,'original.pdf')
    key=next(iter(db['invoices']))
    updated=migrate_registry(db,{'electricity':100},{})
    assert updated['invoices'][key]['supply_id'] is None
    assert updated['invoices'][key]['share_cents']==10015
    assert all(not s['active'] for s in updated['supplies'].values())

def test_manual_assignment_preserves_existing_share():
    db=empty(); sid=save_supply(db,supply(percent='80'))
    r=add(db,invoice())
    change_allocation(db,r['key'],percent=25)
    change_allocation(db,r['key'],supply_id=sid)
    assert r['percent']=='25.00'
    change_allocation(db,r['key'],supply_id=sid,apply_rule=True)
    assert r['percent']=='80.00'
    with pytest.raises(ValueError): save_supply(db,supply(contract_id='IT000E00000002'),sid)

@pytest.mark.parametrize('bad',['NaN','Infinity','-1','101','0.001','abc'])
def test_percentage_validation(bad):
    with pytest.raises(ValueError): percentage(bad)

def test_empty_contract_is_not_active():
    with pytest.raises(ValueError): validate_supply(supply(contract_id=''))

def test_unknown_contract_does_not_match():
    db=empty(); save_supply(db,supply())
    assert find_supply(db['supplies'],invoice(contract_id='')) is None

def test_contract_extraction(monkeypatch):
    from utility_bills import parsers
    def stub(*texts):
        monkeypatch.setattr(parsers,'PdfReader',lambda *args:SimpleNamespace(
            pages=[SimpleNamespace(extract_text=lambda text=t,**kwargs:text) for t in texts]))
    stub('Header','POD:        POTENZA IMPEGNATA:\nIT000E00000001   4 kW')
    assert extract_contract('windtre','electricity',b'%PDF-test')=='IT000E00000001'
    stub('Header','INDIRIZZO DI FORNITURA:        PDR:\nSample         00000000000001')
    assert extract_contract('windtre','gas',b'%PDF-test')=='00000000000001'
    stub('Contratto      0000001234\nFattura n. 00126000000001')
    assert extract_contract('aqp','water',b'%PDF-test')=='0000001234'
    stub('POD: IT000E00000001','POD: IT000E00000002')
    assert extract_contract('windtre','electricity',b'%PDF-test')==''
