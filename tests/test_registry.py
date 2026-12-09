from copy import deepcopy
import pytest
from test_core import SUBJECT,BODY
from utility_bills.parsers import windtre
from utility_bills.ledger import ingest,totals
from utility_bills.management import migrate_management,query
from utility_bills.registry import (
    migrate_registry_031, get_seen, save_source, save_property, invoice_identity,
    add_provenance, public_sources, validate_source,
)

def config(**overrides):
    return dict(name='Mail A',host='imap.example.test',port=993,email='example@example.test',
                password='dummy',folder='Bills',start_date='2024-01-01',active=True)|overrides

def db_one():
    db=dict(invoices={},removed={},seen=['123:1'],errors={'123:2':'failure'},supplies={})
    rec=windtre(SUBJECT,BODY)|{'contract_id':'IT000E00000001','pdf_sha256':'test'}
    ingest(db['invoices'],rec,50,'original.pdf')
    return db,rec

def test_migration_preserves_totals_and_removed():
    db,rec=db_one()
    key=next(iter(db['invoices']))
    db['invoices'][key]['supply_id']='s'
    db['supplies']['s']={'property':'Property A','name':'Sample'}
    other=dict(db['invoices'][key],key='removed',number='removed')
    db['removed']['removed']=other
    before=deepcopy(db)
    out=migrate_registry_031(db,config())
    assert db==before
    assert totals(out['invoices'])==totals(before['invoices'])
    assert out['removed']['removed']['document']=='original.pdf'
    assert out['invoices'][key]['property_id']==out['removed']['removed']['property_id']
    assert get_seen(out,'legacy')=={'123:1'}
    assert out['errors']=={'legacy:123:2':'failure'}
    assert migrate_registry_031(out,config())==out

def test_isolated_sources_and_safe_projection():
    db,_=db_one();db=migrate_registry_031(db,config())
    sid=save_source(db,config(email='another@example.test'))
    assert get_seen(db,sid)==set()
    db['seen'].append(sid+':123:1')
    assert get_seen(db,sid)=={'123:1'}
    assert get_seen(db,'legacy')=={'123:1'}
    assert 'password' not in str(public_sources(db))
    with pytest.raises(ValueError): save_source(db,config())
    with pytest.raises(ValueError): save_source(db,config(folder='Another'),sid)
    updated=validate_source(config(email='another@example.test',password=''),db['sources'][sid])
    assert updated['password']=='dummy'

def test_duplicate_contract_and_distinct_contract():
    db,rec=db_one();db=migrate_registry_031(db,config())
    key,row=invoice_identity(db,rec)
    assert row is not None
    add_provenance(row,'one','123:1');add_provenance(row,'two','123:1');add_provenance(row,'one','123:1')
    assert len(row['source_refs'])==2
    new=rec|{'contract_id':'IT000E00000002'}
    newkey,found=invoice_identity(db,new)
    assert newkey!=key and found is None
    ingest(db['invoices'],new,50,key=newkey)
    assert invoice_identity(db,new)[0]==newkey
    with pytest.raises(ValueError): invoice_identity(db,rec|{'amount_cents':1})
    db['removed'][key]=db['invoices'].pop(key)
    assert invoice_identity(db,rec)[1] is db['removed'][key]

def test_unknown_contract_conflict():
    db,rec=db_one();db=migrate_registry_031(db,config())
    with pytest.raises(ValueError):invoice_identity(db,rec|{'contract_id':'','pdf_sha256':'different'})
    assert invoice_identity(db,rec|{'contract_id':''})[1] is not None

def test_property_totals_are_separate():
    db,rec=db_one();db=migrate_registry_031(db,config())
    a=save_property(db,{'name':'A'});b=save_property(db,{'name':'B'})
    key=next(iter(db['invoices']))
    db['invoices'][key]['property_id']=a
    rec=rec|{'number':'second','property_id':b}
    ingest(db['invoices'],rec,100)
    assert query(db,property_id=a)['totals']['review']==5008
    assert query(db,property_id=b)['totals']['review']==10015
    assert query(db)['totals']['review']==15023
    assert query(db,property_id='unassigned')['total']==0
    assert query(db,property_id=a)['total']==1
    assert 'password' not in str(query(db))

def test_aqp_number_normalization():
    db,rec=db_one()
    rec=rec|{'provider':'aqp','utility':'water','number':'001234','contract_id':'1234567890'}
    ingest(db['invoices'],rec,50)
    db=migrate_registry_031(db,config())
    assert invoice_identity(db,rec|{'number':'0000001234'})[1] is not None
