"""Local ledger, integer cents, explicit review and reimbursement."""
from datetime import date
from .allocations import share_cents, payment


def invoice_key(record):
    return ':'.join(record[k] for k in ('provider','utility','number'))


def ingest(ledger, record, percent, document=None, *, key=None):
    key = key or invoice_key(record)
    if key in ledger:
        return False
    ledger[key] = dict(record, key=key, percent=percent, share_cents=share_cents(record['amount_cents'],percent) if percent is not None else 0,
                       reimbursed_cents=0, status='review', document=document)
    return True


def totals(ledger):
    records = list(ledger.values())
    return dict(review=sum(r['share_cents'] for r in records if r['status']=='review'),
                outstanding=sum(r['share_cents']-r['reimbursed_cents'] for r in records if r['status']=='approved'),
                reimbursed=sum(r['reimbursed_cents'] for r in records if r['status']=='approved'),
                count=len(records), review_count=sum(r['status']=='review' for r in records))


def review(ledger, key, decision):
    r = ledger[key]
    if decision not in ('approved','excluded','review'):
        raise ValueError('Invalid decision')
    if decision == 'approved' and r.get('percent') is None:
        raise ValueError('Assign a supply or an explicit share before approval')
    if r['reimbursed_cents'] and decision != 'approved':
        raise ValueError('Remove reimbursement before changing status')
    r['status'] = decision


def reimburse(ledger, key, amount):
    r = ledger[key]
    if r['status'] != 'approved' or r['share_cents'] < 0 or not 0 <= amount <= r['share_cents']:
        raise ValueError('Approve a positive invoice and specify the total reimbursed, within its share')
    if "allocations" in r:
        payment(r, {"date": date.today().isoformat(), "amount_cents": amount, "note": "Set reimbursement"}, supplier=False)
    else:
        r['reimbursed_cents'] = amount
