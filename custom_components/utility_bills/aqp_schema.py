"""MyAQP billing fields. No login, session or profile data in the ledger."""
import re
from datetime import date, datetime

from .aqp_portal import Supply
from .parsers import ParseError
from .portals import RemoteBill
from .supplies import normalize_contract

SUPPLIES = "getCustomerContractsList"
HISTORY = "getEstrattoConto"
PDF = "createRequestGetDocumentoFattura"


def identifier(value):
    if type(value) not in (int, str) or not re.fullmatch(r"[a-zA-Z0-9._/-]{1,120}", str(value)):
        raise ParseError("Invalid AQP identifier")
    return str(value)


def history_date(value):
    """Recognize unambiguous date representations, not invoice numbers or balances."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    for pattern, fmt in ((r"\d{4}-\d{2}-\d{2}", "%Y-%m-%d"),
                         (r"\d{8}", "%Y%m%d"),
                         (r"\d{2}/\d{2}/\d{4}", "%d/%m/%Y"),
                         (r"\d{2}\.\d{2}\.\d{4}", "%d.%m.%Y")):
        if re.fullmatch(pattern, value):
            try:
                return datetime.strptime(value, fmt).date()
            except ValueError:
                return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T00:00:00(?:\.0+)?(?:Z|\+00:00)?", value):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def verified_issue_dates(rows, known):
    """Calibrate history date columns against actual previously parsed invoice PDFs.

    Never infer a date from the invoice number. Unknown or conflicting columns
    leave the row eligible for normal PDF validation rather than silently dropping it.
    """
    anchors = [(row, known[number]) for row, number in rows if number in known]
    if len({issued for _, issued in anchors}) < 2:
        return known.copy()
    fields = set(anchors[0][0])
    for row, issued in anchors:
        fields = {field for field in fields if history_date(row.get(field)) == issued}
    dates = known.copy()
    for row, number in rows:
        if number in dates or not fields:
            continue
        values = {history_date(row.get(field)) for field in fields}
        if len(values) == 1 and None not in values:
            dates[number] = values.pop()
    return dates


class BillingSchema:
    """One instance per account and serial billing scan. Use portal-provided classes."""

    def __init__(self, account_ids, classes, *, issued_since=None, known_issued=None):
        if not isinstance(account_ids, list) or not account_ids:
            raise ParseError("Missing AQP account")
        self.accounts = [identifier(item) for item in account_ids]
        self.classes = dict(classes)
        self.records = {}
        self.current = None
        self.listed = set()
        self.issued_since = issued_since
        self.known_issued = known_issued or {}
        self.history_stats = dict(history_rows=0, before_cutoff=0, unknown_issue_dates=0)

    def request(self, method, params):
        cls = self.classes.get(method)
        if not isinstance(cls, str) or not cls.startswith("@udd/"):
            raise ParseError("Missing AQP class")
        return dict(namespace="", classname=cls, method=method, params=params,
                    isContinuation=method == PDF, cacheable=False)

    def supplies_request(self):
        return self.request(SUPPLIES, {"accountId": list(self.accounts)})

    def supplies(self, result):
        self.current = None
        self.records.clear()
        self.listed.clear()
        if not isinstance(result, list):
            raise ParseError("Invalid AQP contracts")
        records = {}
        for row in result:
            raw = identifier(row["AQP_Numero_Contratto__c"])
            key = normalize_contract(raw)
            account = row["Account"]
            parent = account["Parent"]
            owner = identifier(account.get("ParentId") or parent.get("Id"))
            if key in records or parent.get("Id", owner) != owner:
                raise ParseError("Conflicting AQP supply")
            records[key] = (raw, identifier(parent["AQP_Business_Partner__c"]),
                            identifier(account["AQP_Conto_Contrattuale__c"]), owner)
        self.records = records
        # The capture establishes field paths but not the meaning of status codes.
        return [Supply(key, None) for key in records]

    def bills_request(self, contract, cursor):
        self.current = None
        if cursor is not None or contract not in self.records:
            raise ParseError("Unknown AQP supply or cursor")
        raw, bp, ca, _ = self.records[contract]
        self.current = contract
        return self.request(HISTORY, dict(codiceBP=bp, codiceCA=ca, numeroContratto=raw))

    def page(self, result):
        key, self.current = self.current, None
        groups = result["response"]
        if not key or not isinstance(groups, list) or len(groups) != 1:
            raise ParseError("Ambiguous AQP history")
        rows = groups[0]["T_EC_ITEMS"]
        if not isinstance(rows, list) or len(rows) > 5000:
            raise ParseError("Invalid AQP history")
        bills = []
        seen = set()
        numbered = []
        for row in rows:
            number = identifier(row["XBLNR"])
            canonical = number.lstrip("0") or "0"
            if not number.isdigit() or canonical in seen:
                raise ParseError("Ambiguous AQP invoice")
            seen.add(canonical)
            numbered.append((row, canonical))
        if self.issued_since is not None:
            dates = verified_issue_dates(numbered, self.known_issued.get(key, {}))
            self.history_stats["history_rows"] += len(numbered)
        else:
            dates = {}
        for row, canonical in numbered:
            number = identifier(row["XBLNR"])
            issued = dates.get(canonical)
            if self.issued_since is not None:
                if issued is None:
                    self.history_stats["unknown_issue_dates"] += 1
                elif issued < self.issued_since:
                    self.history_stats["before_cutoff"] += 1
                    continue
            bills.append(RemoteBill(key, "water", number, number))
        self.listed = {pair for pair in self.listed if pair[0] != key}
        self.listed.update((key, bill.number) for bill in bills)
        return bills, None

    def document_request(self, bill):
        if (bill.utility != "water" or bill.document_id != bill.number
                or (bill.contract, bill.number) not in self.listed):
            raise ParseError("Unlisted AQP document")
        raw, _, _, owner = self.records[bill.contract]
        return self.request(PDF, dict(contratto=raw, fattura=bill.number, recordId=owner))
