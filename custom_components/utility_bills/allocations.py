"""Versioned cost allocations. Integer weights and cents preserve exact splits."""
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from fractions import Fraction


def share_cents(amount, percent):
    value = Decimal(amount) * Decimal(str(percent)) / 100
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def decimal_value(value, maximum):
    try:
        number = Decimal(str(value).replace(",", "."))
        if not number.is_finite() or not 0 <= number <= maximum or number.as_tuple().exponent < -4:
            raise ValueError("Invalid allocation value")
        return number
    except InvalidOperation as exc:
        raise ValueError("Invalid allocation value") from exc


def validate_rule(data, properties):
    mode = data["mode"]
    if mode not in ("equal", "percent", "millesimi"):
        raise ValueError("Unknown allocation method")
    members = {}
    for item in data["members"]:
        pid = item["property_id"]
        if pid not in properties or pid in members:
            raise ValueError("Choose distinct existing properties")
        maximum = 1000 if mode == "millesimi" else 100
        weight = Decimal(1) if mode == "equal" else decimal_value(item["weight"], maximum)
        if weight <= 0:
            raise ValueError("Each participating property needs a positive weight")
        members[pid] = {"weight": str(weight), "recover": str(decimal_value(item["recover"], 100))}
    if not members:
        raise ValueError("Choose at least one property")
    denominator = {"equal": len(members), "percent": 100, "millesimi": 1000}[mode]
    total = sum(Decimal(item["weight"]) for item in members.values())
    if total > denominator or (total < denominator and data.get("external") is not True):
        raise ValueError("Check the sum or explicitly assign the remainder outside the managed properties")
    return {"mode": mode, "members": members, "denominator": denominator,
            "effective": date.fromisoformat(data["effective"]).isoformat()}


def snapshot(amount, rule):
    denominator = rule["denominator"]
    weights = {pid: Fraction(item["weight"]) for pid, item in rule["members"].items()}
    weights[""] = denominator - sum(weights.values())
    exact = {pid: abs(amount) * weight / denominator for pid, weight in weights.items()}
    allocated = {pid: int(q) for pid, q in exact.items()}
    for pid in sorted(exact, key=lambda p: (allocated[p] - exact[p], p))[:abs(amount) - sum(allocated.values())]:
        allocated[pid] += 1
    sign = -1 if amount < 0 else 1
    lines = {}
    for pid, member in rule["members"].items():
        cents = allocated[pid]
        recoverable = int(cents * Fraction(member["recover"]) / 100 + Fraction(1, 2))
        lines[pid] = {"cost_cents": sign*cents, "recoverable_cents": sign*recoverable, "received_cents": 0}
    recover_percent = sum(Decimal(m["weight"]) * Decimal(m["recover"]) for m in rule["members"].values()) / denominator
    return {"allocations": lines, "external_cents": sign * allocated[""], "applied_rule": rule,
            "property_id": "", "shared_costs": {}, "percent": format(recover_percent.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f"),
            "share_cents": sum(line["recoverable_cents"] for line in lines.values()),
            "reimbursed_cents": 0, "rule_conflict": False}


def for_period(record, rules):
    start, end = record["period_start"], record["period_end"]
    if any(start < rule["effective"] <= end for rule in rules):
        return {"percent": None, "share_cents": 0, "property_id": "", "shared_costs": {}, "rule_conflict": True}
    applicable = [rule for rule in rules if rule["effective"] <= start]
    if applicable:
        return snapshot(record["amount_cents"], max(applicable, key=lambda r: (r["effective"], r.get("revision", 0))))
    return {}


def property_lines(row):
    """Adapt older snapshots using original cents, including an unnamed legacy recipient."""
    if "allocations" in row:
        return row["allocations"]
    lines = {pid: {"cost_cents": link["cost_cents"], "recoverable_cents": 0, "received_cents": 0}
             for pid, link in row.get("shared_costs", {}).items()}
    if row.get("property_id") or row.get("share_cents") or row.get("reimbursed_cents"):
        lines[row.get("property_id", "")] = {"cost_cents": row["share_cents"],
            "recoverable_cents": row["share_cents"], "received_cents": row["reimbursed_cents"]}
    return lines


def supplier_state(row):
    paid = row.get("supplier_paid_cents")
    due = row.get("due_cents", row["amount_cents"])
    if paid is None:
        return "unknown"
    if due >= 0 and paid == due:
        return "paid"
    return "partial" if paid else "unpaid"


def payment(row, data, *, supplier):
    day = date.fromisoformat(data["date"]).isoformat()
    amount = data["amount_cents"]
    note = str(data.get("note", "")).strip()
    if type(amount) is not int or day > date.today().isoformat() or len(note) > 300:
        raise ValueError("Invalid payment date, amount or note")
    pid = data.get("property_id")
    if supplier:
        previous = row.get("supplier_paid_cents")
        maximum = row.get("due_cents", row["amount_cents"])
    else:
        if row["status"] != "approved":
            raise ValueError("Approve the invoice before recording a reimbursement")
        lines = property_lines(row)
        if pid is None:
            recipients = [p for p, line in lines.items() if line["recoverable_cents"] > 0]
            if len(recipients) != 1:
                raise ValueError("Select the property receiving the reimbursement")
            pid = recipients[0]
        if pid not in lines:
            raise ValueError("Unknown allocation")
        maximum = lines[pid]["recoverable_cents"]
        previous = lines[pid]["received_cents"]
    if not 0 <= amount <= maximum:
        raise ValueError("Amount exceeds the balance")
    delta = amount - (previous or 0)
    if delta < 0 and not note:
        raise ValueError("Explain the payment correction")
    if amount == previous:
        return None
    detail = {"date": day, "delta_cents": delta, "note": note, "kind": "correction" if delta < 0 else "payment"}
    if supplier:
        row["supplier_paid_cents"] = amount
        row.setdefault("supplier_payments", []).append(detail)
    else:
        if "allocations" in row:
            row["allocations"][pid]["received_cents"] = amount
        row["reimbursed_cents"] += delta
        detail["property_id"] = pid
        row.setdefault("payments", []).append(detail)
    return detail
