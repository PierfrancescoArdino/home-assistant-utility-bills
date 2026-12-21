"""Indicative monthly cost from observed gross bills, independent of allocations."""
from calendar import monthrange
from math import isfinite


def monthly(db, sid, unit, before):
    groups = {}
    for r in db["invoices"].values():
        if r.get("supply_id") != sid or r["status"] != "approved" or r.get("archived"):
            continue
        start = r["period_start"]
        month = start[:7]
        if month >= before or start[8:] != "01":
            continue
        days = monthrange(int(month[:4]), int(month[5:]))[1]
        if r["period_end"] != f"{month}-{days}":
            continue
        groups.setdefault(month, []).append(r)
    result = {}
    for month, rows in sorted(groups.items()):
        r = rows[0]
        if (len(rows) != 1 or r.get("consumption_unit") != unit or r.get("usage_adjustment")
                or r.get("usage_estimated") or r["amount_cents"] <= 0):
            continue
        try:
            volume = float(r["consumption"])
        except (ValueError, KeyError, TypeError):
            continue
        if isfinite(volume) and volume >= 0:
            result[month] = (volume, r["amount_cents"])
    return result


def estimate(history, volume, now):
    samples = list(history.values())[-12:]
    n = len(samples)
    x = sum(v for v, _ in samples)
    if not x or not isfinite(volume) or volume < 0:
        return None
    y = sum(price for _, price in samples)
    avg = y / x
    variance = sum((v-x/n)**2 for v, _ in samples)
    rate = fixed = None
    if n >= 3 and variance > 0:
        slope = sum((v-x/n)*(price-y/n) for v, price in samples) / variance
        intercept = (y-slope*x)/n
        if slope > 0 and intercept >= 0:
            rate, fixed = slope, intercept
    days = monthrange(now.year, now.month)[1]
    elapsed = now.day-1 + (now.hour + now.minute/60)/24
    projected = volume*days/elapsed if elapsed >= 7 else None
    return dict(count=n, average=avg, rate=rate, fixed=fixed, volume=volume,
                projected=projected, cents=round((fixed or 0)+(rate or avg)*projected)
                if projected is not None else None)


def forecasts(db, hass, now, *, capture=False):
    month = now.strftime("%Y-%m")
    result = {}
    for sid, config in db.get("forecast_meters", {}).items():
        if not db["supplies"].get(sid, {}).get("active"):
            continue
        meter = hass.states.get(config["entity"])
        if not meter or meter.attributes.get("unit_of_measurement") != config["unit"]:
            continue
        try:
            volume = float(meter.state)
        except (ValueError, TypeError):
            continue
        history = monthly(db, sid, config["unit"], month)
        data = estimate(history, volume, now)
        if not data:
            continue
        partial = month <= config["partial_until"]
        saved = config["samples"]
        if capture and not partial and now.day >= 15 and month not in saved and data["cents"] is not None:
            saved[month] = data["cents"]
            for key in sorted(saved)[:-24]:
                del saved[key]
        checks = [dict(month=m, forecast=saved[m], actual=history[m][1])
                  for m in sorted(saved) if m in history]
        result[sid] = dict(data, meter=config["entity"], unit=config["unit"], partial=partial,
                           checks=checks, snapshot=saved.get(month))
    return result
