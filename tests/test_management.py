from copy import deepcopy
from datetime import date
import pytest
from test_core import SUBJECT,BODY
from utility_bills.parsers import windtre
from utility_bills.ledger import ingest, totals, review, reimburse
from utility_bills.management import migrate_management, apply, query, manual_record, money

def db_one():
    db=dict(invoices={},seen=['1:1'],errors={},supplies={})
    rec=windtre(SUBJECT,BODY)
    ingest(db['invoices'],rec,50,'original.pdf')
    return db,next(iter(db['invoices']))

def test_migration_preserves_existing_data_and_payment():
    db,key=db_one()
    review(db['invoices'],key,'approved');reimburse(db['invoices'],key,123)
    before=deepcopy(db);out=migrate_management(db)
    assert db==before
    assert totals(out['invoices'])==totals(db['invoices'])
    assert out['seen']==db['seen']
    row=out['invoices'][key]
    assert all(row[k]==v for k,v in db['invoices'][key].items())
    assert row['payments'][0]=={'date':None,'delta_cents':123,'kind':'legacy_balance'}
    assert migrate_management(out)==out

def test_full_lifecycle():
    db,key=db_one();db=migrate_management(db)
    apply(db,key,'review',{'decision':'approved'},'admin',0)
    assert totals(db['invoices'])['outstanding']==5008
    apply(db,key,'payment',{'amount_cents':1000,'date':date.today().isoformat()},'admin',1)
    assert totals(db['invoices'])['outstanding']==4008
    with pytest.raises(ValueError): apply(deepcopy(db),key,'remove',{'confirm':True})
    apply(db,key,'archive',{},'admin',2)
    assert totals(db['invoices'])['outstanding']==4008
    assert query(db)['total']==0 and query(db,status='archive')['total']==1
    apply(db,key,'unarchive',{},'admin',3)
    apply(db,key,'payment',{'amount_cents':5008,'date':date.today().isoformat()},'admin',4)
    assert totals(db['invoices'])['outstanding']==0
    assert sum(x['delta_cents'] for x in db['invoices'][key]['payments'])==5008
    assert len(db['invoices'][key]['audit'])==5

def test_remove_restore_and_revision():
    db,key=db_one();db=migrate_management(db)
    before=deepcopy(db['invoices'][key])
    with pytest.raises(ValueError): apply(db,key,'remove',{})
    apply(db,key,'remove',{'confirm':True},'admin',0)
    assert key in db['removed'] and key not in db['invoices']
    assert totals(db['invoices'])['count']==0
    assert query(db,status='removed')['total']==1
    assert db['seen']==['1:1']
    with pytest.raises(ValueError): apply(db,key,'restore',{},'admin',0)
    apply(db,key,'restore',{},'admin',1)
    assert all(db['invoices'][key][k]==v for k,v in before.items() if k not in ('revision','audit'))
    assert key not in db['removed']

def test_correction_requires_note():
    db,key=db_one();db=migrate_management(db)
    apply(db,key,'review',{'decision':'approved'})
    apply(db,key,'payment',{'amount_cents':200,'date':date.today().isoformat()})
    with pytest.raises(ValueError): apply(deepcopy(db),key,'payment',{'amount_cents':100,'date':date.today().isoformat()})
    apply(db,key,'payment',{'amount_cents':100,'date':date.today().isoformat(),'note':'Correction'})
    assert db['invoices'][key]['payments'][-1]['delta_cents']==-100

def test_query_page_and_privacy():
    db,key=db_one();db=migrate_management(db)
    rec=windtre(SUBJECT,BODY)|{'number':'another','issued':'2025-01-01'}
    ingest(db['invoices'],rec,100)
    db['invoices'][key]['contract_id']='PRIVATE'
    result=query(db,year='2026',limit=1)
    assert result['total']==1
    assert 'contract_id' not in result['items'][0] and 'document' not in result['items'][0]
    assert result['items'][0]['has_pdf']
    assert query(db,limit=1,offset=1)['items'][0]['number']=='another'
    assert query(db,search='another')['total']==1

def test_manual_entry_and_money():
    record,allocation=manual_record(dict(provider='edison',utility='electricity',number='SAMPLE1',
        issued='2026-01-01',due='2026-02-01',period_start='2025-11-01',period_end='2025-12-31',
        amount='123,45',percent='50'),{})
    assert record['amount_cents']==12345 and record['source']=='manual'
    assert allocation['share_cents']==6173
    for invalid in ('NaN','Infinity','1.001','abc'):
        with pytest.raises(ValueError): money(invalid)

def test_allocation_audit():
    db,key=db_one();db=migrate_management(db)
    apply(db,key,'allocation',{'percent':'25.00'})
    assert db['invoices'][key]['share_cents']==2504
    assert db['invoices'][key]['audit'][0]['detail']['after']['percent']=='25.00'
