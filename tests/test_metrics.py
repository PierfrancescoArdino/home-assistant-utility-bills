from datetime import date
from copy import deepcopy
from test_core import SUBJECT,BODY
from utility_bills.parsers import windtre
from utility_bills.ledger import ingest, review, reimburse
from utility_bills.sharing import apply_links
from utility_bills.metrics import accounting, supply_metrics, source_metrics, build_metrics

def fixture():
    db=dict(invoices={},removed={},properties={'a':{'name':'Rental'},'b':{'name':'Home'}},
            supplies={'s':{}},sources={'first':{},'second':{}},seen=['first:1:1','second:1:1','first:1:2'],
            errors={'first:1:2':'failure'},source_health={'first':{'state':'error','last_success':'2026-01-01T10:00:00+00:00'},'second':{'state':'ok'}})
    rec=windtre(SUBJECT,BODY)|{'issued':'2026-12-01','due':'2026-12-31','amount_cents':10001,
                              'property_id':'a','supply_id':'s'}
    ingest(db['invoices'],rec,50)
    key=next(iter(db['invoices']))
    row=db['invoices'][key]
    apply_links(row,{'b':'50'},db['properties'])
    review(db['invoices'],key,'approved')
    reimburse(db['invoices'],key,123)
    return db,key

def test_property_and_global_metrics():
    db,key=fixture();before=deepcopy(db)
    metrics=build_metrics(db,date(2026,12,9))
    a=metrics['property']['a'];b=metrics['property']['b'];g=metrics['global']
    assert a['cost']==5001 and b['cost']==5000 and g['cost']==10001
    assert a['outstanding']==4878 and b['outstanding']==0 and g['outstanding']==4878
    assert a['reimbursed']==123 and b['reimbursed']==0
    assert a['count']==b['count']==g['count']==1
    assert a['month_cost']==5001 and b['year_cost']==5000
    assert a['next_due']=='2026-12-31'
    assert db==before

def test_supplier_aggregate_and_removed():
    db,key=fixture()
    assert supply_metrics(db['invoices'],'s',date(2026,12,9))=={
        'latest_amount':10001,'latest_issued':'2026-12-01','latest_due':'2026-12-31','year_cost':10001,'count':1}
    db['invoices'][key]['archived']=True
    assert accounting(db['invoices'],'a',date(2027,1,1))['cost']==5001
    assert accounting(db['invoices'],'a',date(2027,1,1))['month_cost']==0
    assert accounting(db['invoices'],'a',date(2027,1,1))['next_due'] is None
    db['removed'][key]=db['invoices'].pop(key)
    assert accounting(db['invoices'],'a')['count']==0
    assert supply_metrics(db['invoices'],'s')['latest_amount'] is None

def test_source_metrics_isolation():
    db,_=fixture()
    a=source_metrics(db,'first');b=source_metrics(db,'second')
    assert a['processed']==2 and a['errors']==1 and a['connected'] is False
    assert a['last_success']=='2026-01-01T10:00:00+00:00'
    assert b['processed']==1 and b['errors']==0 and b['connected'] is True
    assert source_metrics(db,'missing')['connected'] is None
