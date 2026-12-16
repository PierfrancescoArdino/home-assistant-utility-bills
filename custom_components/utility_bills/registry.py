"""Independent mailbox sources, properties and invoice identities."""
from copy import deepcopy
from datetime import date
import hashlib
import re
from uuid import uuid4
from .ledger import invoice_key
from .supplies import normalize_contract
from .sharing import canonical_utility

LEGACY_SOURCE = 'legacy'

def all_rows(db):
    yield from db['invoices'].items()
    yield from db.get('removed',{}).items()

def source_identity(s):
    return (s['host'].lower(), s['port'], s['email'], s['folder'])

def validate_source(s, previous=None):
    prev=previous or {}
    name=str(s['name']).strip()
    host=str(s['host']).strip().lower()
    email=str(s['email']).strip()
    folder=str(s['folder']).strip()
    password=s.get('password') or prev.get('password')
    if not name or len(name)>100 or not re.fullmatch(r'[a-z0-9][a-z0-9.-]{0,252}',host):
        raise ValueError('Invalid source name or IMAP host')
    if not email or len(email)>254 or any(c in email for c in '\r\n\0') or not password:
        raise ValueError('Username and password required')
    if not folder or len(folder)>250 or not folder.isascii() or any(c in folder for c in '\r\n"\\'):
        raise ValueError('Use an ASCII folder without quotes or backslashes')
    port=int(s.get('port',993))
    if not 1<=port<=65535:
        raise ValueError('Invalid port')
    start=date.fromisoformat(s['start_date']).isoformat()
    result=dict(name=name, host=host,port=port,email=email,password=password,folder=folder,
                start_date=start,active=bool(s.get('active',True)),
                gmail_app_password=bool(s.get('gmail_app_password',host=='imap.gmail.com')))
    if previous and source_identity(previous)!=source_identity(result):
        raise ValueError('Create a new source when changing host, account or folder')
    return result

def migrate_registry_031(db, config):
    """Keep record keys, PDF filenames, monetary values and old UID tombstones."""
    updated=deepcopy(db)
    if 'sources' in updated:
        return updated
    updated['sources']={}
    if config.get('email') and config.get('password'):
        updated['sources'][LEGACY_SOURCE]=validate_source({
            'name':'Primary mailbox','host':config.get('host','imap.gmail.com'),
            'port':config.get('port',993),'email':config['email'],'password':config['password'],
            'folder':config['folder'],'start_date':config['start_date'],'active':True})
    updated['source_health']={}
    updated['seen']=[LEGACY_SOURCE+':'+x for x in updated.get('seen',[])]
    updated['errors']={LEGACY_SOURCE+':'+k:v for k,v in updated.get('errors',{}).items()}
    updated['properties']={}
    labels={}
    for s in updated['supplies'].values():
        label=s.get('property','').strip()
        if label:
            if label not in labels:
                labels[label]=uuid4().hex
                updated['properties'][labels[label]]={'name':label,'active':True}
            s['property_id']=labels[label]
        else:
            s['property_id']=''
    for _, row in all_rows(updated):
        row['property_id']=updated['supplies'].get(row.get('supply_id'),{}).get('property_id','')
        row.setdefault('source_refs',[])
    return updated

def save_property(db, values, pid=None):
    name=str(values['name']).strip()
    if not name or len(name)>100:
        raise ValueError('Invalid property name')
    pid=pid or uuid4().hex
    if any(k!=pid and p['name'].casefold()==name.casefold() for k,p in db['properties'].items()):
        raise ValueError('Duplicate property name')
    db['properties'][pid]={'name':name,'active':bool(values.get('active',True))}
    return pid

def save_source(db, values, sid=None):
    sid=sid or uuid4().hex
    source=validate_source(values,db['sources'].get(sid))
    if any(k!=sid and s.get('kind','imap')=='imap' and source_identity(s)==source_identity(source) for k,s in db['sources'].items()):
        raise ValueError('Mailbox already configured; edit existing source')
    db['sources'][sid]=source
    return sid

def get_seen(db,sid):
    prefix=sid+':'
    return {x[len(prefix):] for x in db['seen'] if x.startswith(prefix)}

def invoice_identity(db, record):
    """Return stable key and existing row (including removed), or a new key.

    Same invoice number on two known distinct contracts is legitimate.
    Unknown contracts with a matching number are ambiguous, not auto-merged.
    Existing legacy keys are never rewritten.
    """
    base=invoice_key(record)
    # AQP represents invoice numbers with varying leading zeroes.
    def num(r):
        v=str(r['number'])
        return (v.lstrip('0') or '0') if r['provider'] in ('aqp', 'edison') and v.isdigit() else v
    contract=normalize_contract(record.get('contract_id'))
    matches=[]
    ambiguous=False
    for key,row in all_rows(db):
        if (row['provider'],canonical_utility(row['utility']),num(row))!=(record['provider'],canonical_utility(record['utility']),num(record)):
            continue
        other=normalize_contract(row.get('contract_id'))
        if contract and other and contract==other:
            matches.append((key,row))
        elif not contract or not other:
            # Identical PDF hash is positive evidence even without contract.
            if record.get('pdf_sha256') and row.get('pdf_sha256')==record['pdf_sha256']:
                matches.append((key,row))
            else:
                ambiguous=True
    if ambiguous or len(matches)>1:
        raise ValueError('Ambiguous invoice identity; review duplicate candidates')
    if matches:
        key,row=matches[0]
        if (any(row.get(k)!=record.get(k) for k in ('amount_cents','issued','due','period_start','period_end'))
                or row.get('due_cents', row['amount_cents']) != record.get('due_cents', record['amount_cents'])):
            raise ValueError('Conflicting invoice with same contract and number')
        return key,row
    if base not in db['invoices'] and base not in db.get('removed',{}):
        return base,None
    key=base+':'+hashlib.sha256(contract.encode()).hexdigest()[:20]
    if key in db['invoices'] or key in db.get('removed',{}):
        raise ValueError('Invoice key collision')
    return key,None

def add_provenance(row,sid,uid):
    refs=row.setdefault('source_refs',[])
    ref={'source_id':sid,'uid':uid}
    if ref not in refs:
        refs.append(ref)

def public_sources(db):
    return [{'id':sid,'name':s['name'],'active':s['active'],'kind':s.get('kind','imap'),
             'health':db.get('source_health',{}).get(sid,{'state':'not_checked'})}
            for sid,s in db.get('sources',{}).items()]


def migrate_billing(db):
    if db.get("billing_version", 0) >= 4:
        return
    for collection in ("invoices", "removed"):
        for row in db.get(collection, {}).values():
            row.setdefault("supplier_paid_cents", None)
            row.setdefault("export_enabled", False)
    db.setdefault("drive_routes", {})
    db.setdefault("candidates", {})
    db["billing_version"] = 4
