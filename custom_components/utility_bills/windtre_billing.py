"""WINDTRE energy billing. Transport supplies authenticated POST responses.

The metadata returned by document search is not an invoice attachment.
"""
from datetime import date
from decimal import Decimal
import re

BASE = "https://mule-api-production.windtrelucegas.it/clientadobe/api/v1"


class BillingError(ValueError):
    """Fixed diagnostic codes only."""


def unpack(status, data):
    error = data.get("error") if isinstance(data, dict) else None
    codes = [status, error.get("status") if isinstance(error, dict) else None]
    if 429 in codes:
        raise BillingError("rate_limited")
    if 401 in codes or 403 in codes:
        raise BillingError("authorization_required")
    if status != 200 or error or not isinstance(data, dict) or not isinstance(data.get("body"), dict):
        raise BillingError("invalid_response")
    return data["body"]


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value):
        raise BillingError("invalid_identifier")
    return value


def supplies(body):
    if body.get("result") != "OK" or not isinstance(body.get("contracts"), list):
        raise BillingError("invalid_contracts")
    seen = set()
    for c in body["contracts"]:
        kind = {"LUCE": "electricity", "GAS": "gas"}.get(c.get("commodity"))
        if c.get("status") != "Attivo" or not kind:
            continue
        point = identifier(c["podPdr"]["identificationCode"])
        code = identifier(c["userPracticeCode"])
        if (kind, point) in seen:
            raise BillingError("duplicate_supply")
        seen.add((kind, point))
        yield kind, point, code


def bills(body, start, end):
    if not isinstance(body.get("result"), list):
        raise BillingError("invalid_history")
    unique = {}
    for item in body["result"]:
        issued = date.fromisoformat(item["issueDate"])
        if not start <= issued <= end:
            continue
        key = identifier(item["idLeva"])
        amount = Decimal(str(item["totalAmount"]))
        if not amount.is_finite() or amount.as_tuple().exponent < -2:
            raise BillingError("invalid_amount")
        row = (issued.isoformat(), int(amount * 100))
        if unique.setdefault(key, row) != row:
            raise BillingError("conflicting_bill")
    return unique


def document(body, key, point):
    docs = body.get("documents")
    if body.get("truncated") is not False or not isinstance(docs, list):
        raise BillingError("incomplete_search")
    if not docs:
        return None
    if len(docs) != 1:
        raise BillingError("ambiguous_document")
    doc = docs[0]
    for name, value in (("IdNumber", key), ("PodPdr", point)):
        if [f.get("value") for f in doc["fields"] if f.get("name") == name] != [value]:
            raise BillingError("document_mismatch")
    ref = doc.get("uniqueKey")
    if not isinstance(ref, str) or not ref.strip():
        raise BillingError("missing_reference")
    return ref


async def history(post, selected, today):
    """post(url, payload) returns (HTTP status, JSON). Never request unselected supplies."""
    try:
        start = today.replace(year=today.year - 1)
    except ValueError:
        start = today.replace(year=today.year - 1, day=28)
    contracts = list(supplies(unpack(*await post(BASE + "/customer/contract", None))))
    if not selected or not set(selected).issubset({(k, p) for k, p, _ in contracts}):
        raise BillingError("selection_changed")
    result = {}
    for kind, point, code in contracts:
        if (kind, point) not in selected:
            continue
        payload = {"pod": point, "startDate": start.isoformat(), "endDate": today.isoformat()}
        body = unpack(*await post(BASE + "/customer/contract/" + code + "/bill", payload))
        result[kind, point] = bills(body, start, today)
    return result


async def search(post, point, key):
    """One explicit lookup. No fan-out or automatic retry when throttled."""
    body = unpack(*await post(BASE + "/document/search/bill", {"idNumber": [identifier(key)]}))
    return document(body, key, point)
