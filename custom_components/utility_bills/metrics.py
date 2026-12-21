"""Read-only projections for native HA entities; never mutate the ledger."""
from datetime import date
from .ledger import totals
from .allocations import supplier_state, property_lines

SOURCE_FAILURES = {"auth_required", "error", "stale", "check_layout"}
from .sharing import belongs, project

def accounting(rows, property_id='', today=None):
    today=today or date.today()
    period=today.isoformat()
    scoped={k:project(r,property_id) for k,r in rows.items() if belongs(r,property_id)}
    result=totals(scoped)
    visible=[r for r in scoped.values() if r['status']!='excluded']
    approved=[r for r in visible if r['status']=='approved']
    result['cost']=sum(r['view_cost_cents'] for r in approved)
    result['pending_cost']=sum(r['view_cost_cents'] for r in visible if r['status']=='review')
    result['month_cost']=sum(r['view_cost_cents'] for r in approved if r['issued'][:7]==period[:7])
    result['year_cost']=sum(r['view_cost_cents'] for r in approved if r['issued'][:4]==period[:4])
    result['managed_cost'] = (sum(sum(line['cost_cents'] for pid,line in property_lines(row).items() if pid)
                                  for row in rows.values() if row['status']=='approved')
                              if not property_id else result['cost'])
    result['open_bills'] = sum(balance(row, property_id) > 0 for row in rows.values())
    result['next_due']=min((r['due'] for r in visible if r['due']>=period and supplier_state(r)!='paid'),default=None)
    return result

def balance(row, pid):
    if row["status"] != "approved" or not belongs(row, pid):
        return 0
    scoped = project(row, pid)
    return max(0, scoped["share_cents"] - scoped["reimbursed_cents"])


def statement(db, pid, month=None):
    if pid not in db["properties"]:
        raise ValueError("Unknown property")
    items = []
    for row in sorted(db["invoices"].values(), key=lambda r: (r["issued"], r["key"])):
        if month and row["issued"][:7] != month:
            continue
        amount = balance(row, pid)
        if amount:
            items.append({"key": row["key"], "number": row.get("number", ""), "issued": row["issued"],
                          "has_pdf": bool(row.get("document")), "utility": row["utility"], "provider": row["provider"],
                          "period_start": row["period_start"], "period_end": row["period_end"],
                          "outstanding_cents": amount})
    total = sum(item["outstanding_cents"] for item in items)
    def euros(cents):
        return f"{cents // 100},{cents % 100:02d} €"
    name = db["properties"][pid]["name"]
    labels = {"electricity":"Elettricità", "gas":"Gas", "water":"Acqua", "condominium":"Condominio"}
    lines = [f"{name} · Resoconto bollette" + (f" · {month}" if month else "")]
    for item in items:
        lines.append(f"{labels.get(item['utility'], item['utility'])} · {item['provider'].upper()} · "
                     f"{item['period_start']} – {item['period_end']} · {euros(item['outstanding_cents'])}")
    lines.append(f"Totale da rimborsare: {euros(total)}")
    return {"property_id": pid, "property_name": name, "count": len(items),
            "total_cents": total, "items": items, "message": "\n".join(lines)}


def supply_metrics(rows,sid,today=None):
    today=today or date.today()
    records=[r for r in rows.values() if r.get('supply_id')==sid and r['status']!='excluded']
    latest=max(records,key=lambda r:(r['issued'],r['key']),default=None)
    return {'latest_amount':latest['amount_cents'] if latest else None,
            'latest_issued':latest['issued'] if latest else None,
            'latest_due':latest['due'] if latest else None,
            'year_cost':sum(r['amount_cents'] for r in records if r['status']=='approved' and r['issued'][:4]==str(today.year)),
            'count':len(records)}

def source_metrics(db,sid):
    prefix=sid+':'
    health=db.get('source_health',{}).get(sid,{})
    return {'processed':sum(k.startswith(prefix) for k in db['seen']),
            'errors':sum(k.startswith(prefix) for k in db['errors']),
            'last_success':health.get('last_success'),
            'connected':True if health.get('state') == 'ok' else False if health.get('state') in SOURCE_FAILURES else None}

def build_metrics(db,today=None):
    rows=db['invoices']
    return {'global':accounting(rows,today=today),
            'property':{pid:accounting(rows,pid,today) for pid in db['properties']},
            'supply':{sid:supply_metrics(rows,sid,today) for sid in db['supplies']},
            'source':{sid:source_metrics(db,sid) for sid in db['sources']}}
