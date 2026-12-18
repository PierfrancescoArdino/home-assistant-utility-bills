"""MyAQP HTTP. Local HAR verification and sync with an authorized HTTP client."""
import argparse
import asyncio
import hashlib
import json
import logging
from pathlib import Path
from urllib.parse import urlsplit
import warnings

if __package__:
    from .aqp_har_riepilogo import body_object, LOGIN_METHODS
    from .aqp_test_locale import portal, response_body
    from .aqp_verifica import auth_signals
else:
    from aqp_har_riepilogo import body_object, LOGIN_METHODS
    from aqp_test_locale import portal, response_body
    from aqp_verifica import auth_signals

from _aqp_local.aqp_schema import BillingSchema, SUPPLIES, HISTORY, PDF
from _aqp_local.portals import validate_document
from _aqp_local.supplies import normalize_contract

METHODS = (SUPPLIES, HISTORY, PDF)
PUBLIC = {"s", "services", "webruntime", "api", "apex", "execute", "lwr", "runtime",
          "v1", "v2", "v3", "apexrest", "sfsites", "site", "aura", "web"}


def digest(*values):
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def official(parts):
    return (parts.scheme == "https" and parts.hostname in ("my.aqp.it", "www.my.aqp.it")
            and parts.username is None and parts.port in (None, 443))


def route(parts):
    # Unknown path components, query values, IDs and headers must not enter logs.
    return "/" + "/".join(x if x in PUBLIC else "*" for x in parts.path.strip("/").split("/"))


def operations(entries):
    for index, item in enumerate(entries, 1):
        req = item.get("request", {})
        if req.get("method") != "POST":
            continue
        url = urlsplit(req.get("url", ""))
        if not official(url):
            continue
        body = body_object(req.get("postData") or {}) or {}
        method = body.get("method")
        if method not in METHODS + tuple(LOGIN_METHODS):
            continue
        status = item.get("response", {}).get("status")
        names = {str(h.get("name", "")).lower() for h in req.get("headers", [])}
        info = dict(indice=index, metodo=method, http=status if type(status) is int else None,
                    percorso=route(url), query_presente=bool(url.query),
                    endpoint_base_uguale=url._replace(query="", fragment="").geturl()==portal.ENDPOINT,
                    autorizzazione_presente="authorization" in names,
                    cookie_presenti="cookie" in names or bool(req.get("cookies")),
                    csrf_presente=any("csrf" in h or "xsrf" in h for h in names))
        yield info, body if method in METHODS else None


# Only protocol labels can leave the local capture. Never echo arbitrary keys.
QUERY_KEYS = {"language", "lang", "locale", "asGuest", "guest", "version", "v",
              "aura.ApexAction.execute", "aura.ApexAction", "action", "method",
              "namespace", "classname", "cacheable", "isGuest", "app", "context",
              "site", "siteId", "networkId", "lwr", "r", "requestId", "a", "t", "_"}
QUERY_KEYS.update({"htmlEncode", "isPreview", "isDraft", "isMobile", "isLwr", "isLWR",
                   "isContinuation", "isCacheable", "isCSR", "isSSR", "isPublic",
                   "cacheBust", "cache", "apexClass", "apexMethod", "className",
                   "methodName", "formFactor", "appId", "aura", "aura.context",
                   "apiVersion", "pageId", "site", "sitePrefix", "urlPrefix",
                   "communityId", "time", "timestamp", "source", "debug", "format"})
BODY_KEYS = {"namespacePrefix", "isCacheable", "continuation",
             "isContinuation", "cacheable", "isStorable", "isBackground",
             "isBatchable", "isCancellable", "isQueueable", "isReadOnly",
             "isGuest", "isAura", "isLwc", "isLWR", "isPortal", "isPublic",
             "language", "locale", "version", "action", "context", "options",
             "methodName", "className", "descriptor", "apexClass", "attributes",
             "params", "method", "classname", "id", "requestId", "type"}
CSRF_NAMES = {"x-csrf-token", "x-xsrf-token", "csrf-token", "x-sfdc-csrf-token",
              "x-sfdc-page-scope-id", "x-sfdc-request-id", "x-lwr-csrf-token",
              "x-sfdc-lwr-csrf-token", "x-sfdc-community-id", "x-sfdc-app-context",
              "x-sfdc-aura-token", "x-requested-with", "origin", "referer"}


def shape(value):
    if value is None:
        return "null"
    if value == "":
        return "vuoto"
    if type(value) is bool:
        return "booleano"
    return {str: "testo", list: "lista", dict: "oggetto"}.get(type(value), "numero")


def query_check(query, body):
    """Compare locally, emitting only finite classifications and protocol labels."""
    languages = [value for key, value in query if key == "language"]
    language = languages[0] if len(languages) == 1 and languages[0] in portal.LANGUAGES else None
    guests = [value for key, value in query if key == "asGuest"]
    flags = [value for key, value in query if key == "htmlEncode"]
    html_encode = flags == ["true"] if flags in (["true"], ["false"]) else None
    method = body["method"]
    cls = body.get("classname")
    extras = []
    for key, value in query:
        if key in {"language", "asGuest"} or (key == "htmlEncode" and html_encode is not None):
            continue
        if key == method:
            label = "nome_metodo"
        elif key == cls:
            label = "nome_classe"
        elif method in key:
            label = "contiene_metodo"
        else:
            label = key if key in QUERY_KEYS else "*"
        kind = ("vuoto" if not value else "metodo" if value == method else
                "classe" if value == cls else "contiene_metodo" if method in value else
                "booleano" if value in ("true", "false") else
                "numerico" if value.isdecimal() else "altro")
        extras.append([label, kind])
    return dict(lingua=language, asGuest_false=guests == ["false"], htmlEncode=html_encode,
                query_completa=bool(language and sorted(query) ==
                                    sorted(portal.billing_query(language, html_encode=html_encode).items())),
                residui=extras)


def transport(entries, indices):
    """Report transport metadata for selected operations, without session values."""
    from urllib.parse import parse_qsl

    result = []
    for index in indices:
        entry = entries[index - 1]
        req = entry["request"]
        body = body_object(req["postData"])
        if not body or body.get("method") not in METHODS:
            raise ValueError()
        url = urlsplit(req["url"])
        if not official(url):
            raise ValueError()
        query = parse_qsl(url.query, keep_blank_values=True, max_num_fields=100)
        fields = sorted(body.keys() - {"namespace", "classname", "method", "params",
                                       "isContinuation", "cacheable"})
        headers = {h["name"].lower() for h in req.get("headers", [])}
        result.append(dict(
            indice=index,
            namespace_vuoto=body.get("namespace") == "",
            confronto=query_check(query, body),
            query=[key if key in QUERY_KEYS else "*" for key, _ in query],
            extra=[(key if key in BODY_KEYS else "*", shape(body[key])) for key in fields],
            intestazioni=sorted(headers & CSRF_NAMES),
            csrf_altro=any("csrf" in h or "xsrf" in h for h in headers - CSRF_NAMES),
            post_json=str(req["postData"].get("mimeType", "")).lower().split(";")[0].strip()
                      == "application/json",
        ))
    return result


class Recorded:
    """Compare native request bodies to the capture, never send a recorded request."""
    def __init__(self, rows, entries):
        self.rows = iter(rows)
        self.entries = entries

    async def read(self, request, limit):
        info, body = next(self.rows)
        if info["http"] != 200 or info["metodo"] != request["method"]:
            raise ValueError()
        info["campi_diversi"] = [k for k,v in request.items() if body.get(k, False) != v]
        info["campi_extra"] = len(body.keys() - request.keys())
        if info["campi_diversi"]:
            raise ValueError()
        raw = response_body(self.entries[info["indice"]-1])
        if len(raw) > limit:
            raise ValueError()
        return portal._result(raw)


async def verify(entries, indices=None, config=None):
    rows = list(operations(entries))
    report = dict(modalita="har_locale", segnali=auth_signals(entries),
                  operazioni=[info for info,_ in rows], esito="sequenza_incompleta")
    if indices:
        chosen = [r for r in rows if r[0]["indice"] in indices]
    else:
        chosen = []
        for row in reversed(rows):
            if row[0]["metodo"] == METHODS[2-len(chosen)]:
                chosen.insert(0,row)
                if len(chosen)==3:
                    break
    if [r[0]["metodo"] for r in chosen] != list(METHODS):
        return report
    report["indici"] = [r[0]["indice"] for r in chosen]
    report["esito"] = "verifica_incompleta"
    try:
        supply, history, doc = [body for _,body in chosen]
        schema = BillingSchema(supply["params"]["accountId"],
                               {body["method"]:body["classname"] for _,body in chosen})
        key = normalize_contract(history["params"]["numeroContratto"])
        client = portal.MyAQP(Recorded(chosen, entries), schema, [key])
        report["fase"] = "forniture_storico"
        bills = [bill async for bill in client.bills()]
        report.update(forniture=len(schema.records), righe=len(bills), fase="pdf")
        bill, = [b for b in bills if b.number == str(doc["params"]["fattura"])]
        if config is not None:
            report["fase"] = "configurazione"
            if digest(key, schema.records[key]) != config["binding"]:
                report["esito"] = "fornitura_diversa"
                return report
            report["stessa_fornitura"] = True
            report["gia_elaborata"] = digest(key, bill.number) in config["seen"]
            report["fase"] = "pdf"
        pdf = await client.download(bill, max_bytes=portal.MAX_PDF)
        validate_document("aqp", bill, pdf)
        report.update(esito="http_verificato_su_har", pdf_verificati=1)
    except (ValueError, KeyError, TypeError, RuntimeError, IndexError, RecursionError):
        return report
    return report


async def sync_http(client, config, commit=None):
    """Use a MyAQP client with a provider-authorized session. No browser state.

    The caller owns persistence. Commit must persist the validated original
    and its cursor together. A missing commit callback is a read-only check.
    """
    if len(client.selected) != 1:
        return {"state":"selection_required"}
    try:
        bills = [bill async for bill in client.bills()]
        contract, = client.selected
        if digest(contract, client.schema.records[contract]) != config["binding"]:
            return {"state":"selection_mismatch"}
        seen = set(config["seen"])
        pending = [b for b in bills if digest(b.contract,b.number) not in seen]
        report = dict(state="ok", righe=len(bills), da_elaborare=len(pending), depositati=0)
        if not pending:
            return report
        bill = pending[0]
        pdf = await client.download(bill, max_bytes=portal.MAX_PDF)
        record = validate_document("aqp",bill,pdf)
    except portal.ReauthenticationRequired:
        return {"state":"auth_required"}
    except (ValueError, KeyError, TypeError):
        return {"state":"invalid_response"}
    except RuntimeError:
        return {"state":"unavailable"}
    report["pdf_verificati"] = 1
    if commit is not None:
        await commit(record, pdf, digest(bill.contract,bill.number))
        report.update(depositati=1, da_elaborare=len(pending)-1)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=["check"])
    parser.add_argument("--har",required=True,type=Path,help="File HAR locale con risposte")
    parser.add_argument("--config", type=Path, help="Confronta anche aqp-verified.json")
    parser.add_argument("--indici",type=int,nargs=3,metavar=("FORNITURE","STORICO","PDF"))
    parser.add_argument("--trasporto", action="store_true",
                        help="Riepilogo compatto della struttura HTTP senza valori")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    try:
        if args.har.stat().st_size>250_000_000:
            raise ValueError()
        entries=json.loads(args.har.read_text(encoding="utf-8-sig"))["log"]["entries"]
        if args.indici and not (1<=args.indici[0]<args.indici[1]<args.indici[2]<=len(entries)):
            raise ValueError()
        config = json.loads(args.config.read_text()) if args.config else None
        result = asyncio.run(verify(entries, args.indici, config))
        if args.trasporto and "indici" in result:
            ops = result.pop("operazioni")
            result["differenze_corpo"] = [dict(indice=op["indice"], campi=op["campi_diversi"])
                                           for op in ops if op.get("campi_diversi")]
            result["trasporto"] = transport(entries, result["indici"])
    except Exception:
        parser.exit(1,"HAR, configurazione o indici non validi. Verifica il file locale e il limite di 250 MB.\n")
    print(json.dumps(result,indent=2))
    return int(result["esito"]!="http_verificato_su_har")


if __name__=="__main__":
    raise SystemExit(main())
