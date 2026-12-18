"""MyAQP billing fields. No login, session or profile data in the ledger."""
import re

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


class BillingSchema:
    """One instance per account and serial billing scan. Use portal-provided classes."""

    def __init__(self, account_ids, classes):
        if not isinstance(account_ids, list) or not account_ids:
            raise ParseError("Missing AQP account")
        self.accounts = [identifier(item) for item in account_ids]
        self.classes = dict(classes)
        self.records = {}
        self.current = None
        self.listed = set()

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
        for row in rows:
            number = identifier(row["XBLNR"])
            canonical = number.lstrip("0") or "0"
            if not number.isdigit() or canonical in seen:
                raise ParseError("Ambiguous AQP invoice")
            seen.add(canonical)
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
