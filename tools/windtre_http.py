"""Summarize WINDTRE OAuth and billing evidence offline. Never export credential values."""
import argparse
import base64
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

FIELDS = ("access_token", "refresh_token", "expires_in", "token_type", "scope",
          "refresh_expires_in", "error", "error_description")
BILLING = re.compile(r"fattur|bollett|invoice|billing|bill(?:s|/|$)", re.I)


def response_json(content):
    raw = content.get("text", "")
    if not isinstance(raw, str) or not raw or len(raw) > 256_000:
        return {}
    try:
        if content.get("encoding") == "base64":
            raw = base64.b64decode(raw, validate=True).decode("utf-8")
        obj = json.loads(raw)
    except (ValueError, RecursionError):
        return {}
    return obj if isinstance(obj, dict) else {}


def present(value):
    return isinstance(value, str) and bool(value.strip()) and value.lower() not in {
        "[redacted]", "redacted", "null", "***", "<redacted>"}


def refresh_event(post, response):
    fields = parse_qs(post.get("text") or "", max_num_fields=100)
    for param in post.get("params", []):
        if param.get("name") in {"grant_type", "refresh_token"}:
            fields.setdefault(param["name"], [param.get("value")])
    if fields.get("grant_type") != ["refresh_token"]:
        return None
    status = response.get("status")
    status = status if type(status) is int and 100 <= status <= 599 else None
    body = response_json(response.get("content", {}))
    data = body.get("data") if isinstance(body.get("data"), dict) and "access_token" not in body else body
    event = {"http": status, "campi": [k for k in FIELDS if k in data],
             "struttura": "data" if data is not body else "radice",
             "esito": "non_dimostrato", "rotazione": "non_verificabile"}
    if body.get("error") or data.get("error") or (status and status >= 400):
        event["esito"] = "errore"
    elif status and 200 <= status < 300 and present(data.get("access_token")):
        event["esito"] = "access_token_restituito"
        previous = fields.get("refresh_token", [None])[0]
        current = data.get("refresh_token")
        if present(previous) and present(current):
            event["rotazione"] = "cambiato" if previous != current else "invariato"
        for k in ("expires_in", "refresh_expires_in"):
            n = data.get(k)
            if isinstance(n, (int, str)) and re.fullmatch(r"[0-9]{1,9}", str(n)):
                event[k] = int(n)
    return event


def billing_metadata(path, res):
    """Fixed labels only. URLs, arbitrary JSON keys and document bodies stay local."""
    content = res.get("content", {})
    mime = content.get("mimeType", "").split(";")[0].strip().lower()
    if mime == "application/pdf":
        return {"tipo": "pdf"}
    if not BILLING.search(path):
        return None
    tags = set()
    def visit(value, depth=0):
        if depth > 5:
            return
        if isinstance(value, dict):
            for key, child in value.items():
                if key.lower() in {"commodity", "utility", "supplytype", "commoditytype", "servicetype"} and isinstance(child, str):
                    tag = {"electricity": "luce", "luce": "luce", "power": "luce",
                           "energia elettrica": "luce", "gas": "gas", "gas naturale": "gas"}.get(child.strip().lower())
                    if tag:
                        tags.add(tag)
                visit(child, depth + 1)
        elif isinstance(value, list):
            for child in value[:50]:
                visit(child, depth + 1)
    visit(response_json(content))
    return {"tipo": "possibile_storico", "utenze_riconosciute": sorted(tags)}


# Only known labels are emitted, even for malformed or unrecognized responses.
ROUTES = [
    (r"/document/download/[^/]+", "download_pdf"),
    (r"/document/[^/]+/bills?", "documento"),
    (r"/contract/[^/]+/bills?", "storico"),
    (r"/customer/contracts?", "contratti"),
    (r"/customer", "cliente"),
    (r"/consumption", "consumi"),
    (r"/reading", "letture"),
    (r"/unpaid", "insoluti"),
]
KNOWN = {k.lower(): k for k in (
    "idLeva", "idNumber", "documents", "uniqueKey", "userPracticeCode", "podPdr",
    "billId", "invoiceId", "documentId", "contractId", "customerId", "billNumber",
    "invoiceNumber", "issueDate", "dueDate", "paymentStatus", "totalAmount", "residualAmount",
    "pod", "pdr", "page", "size", "pageSize", "offset", "limit", "startDate", "endDate",
    "bill", "bills", "invoices", "contracts", "documents", "pdf", "fileName", "base64",
    "status", "errorCodes", "messages", "data", "commodity", "utility", "supplyType",
    "serviceType", "documentAvailable", "pdfAvailable", "downloadable", "available",
)}
UNAVAILABLE = re.compile(r"(?:bolletta|fattura|documento|pdf)\s+non\s+(?:è\s+)?(?:ancora\s+)?disponibile\b", re.I)


def json_body(content):
    raw = content.get("text")
    if not isinstance(raw, str) or not raw:
        return None, "corpo_assente"
    if len(raw) > 16_000_000:
        return None, "oltre_limite"
    try:
        if content.get("encoding") == "base64":
            binary = base64.b64decode(raw, validate=True)
            if binary.startswith(b"%PDF-"):
                return None, "pdf"
            raw = binary.decode("utf-8-sig")
        if raw.startswith("%PDF-"):
            return None, "pdf"
        if raw.lstrip().startswith("<"):
            return None, "markup"
        if raw.lstrip().startswith("JVBERi0"):
            return None, "pdf_base64"
        return json.loads(raw), "json"
    except (ValueError, RecursionError):
        return None, "non_json"


def inspect_body(obj):
    fields, tags, signals = set(), set(), set()
    rows = 0

    def visit(value, depth=0):
        nonlocal rows
        if depth > 10:
            return
        if isinstance(value, dict):
            keys = {k.lower() for k in value}
            if keys & {"idleva", "issuedate", "billnumber", "invoicenumber", "billid", "invoiceid"} and keys & {
                    "totalamount", "paymentstatus", "residualamount", "duedate"}:
                rows += 1
            for k, v in value.items():
                key = k.lower()
                if key in KNOWN:
                    fields.add(KNOWN[key])
                if key in ("pod", "pdr") and isinstance(v, str) and v.strip():
                    tags.add("luce" if key == "pod" else "gas")
                if key in ("commodity", "utility", "supplytype", "commoditytype", "servicetype") and isinstance(v, str):
                    tag = {"electricity":"luce", "luce":"luce", "power":"luce", "energia elettrica":"luce",
                           "gas":"gas", "gas naturale":"gas"}.get(v.strip().lower())
                    if tag:
                        tags.add(tag)
                if key in ("documentavailable", "pdfavailable", "downloadable") and v is False:
                    signals.add("flag_documento_non_disponibile")
                if (key == "errorcodes" and v) or (key == "status" and str(v).upper() in {"ERROR", "KO", "FAIL", "FAILED"}):
                    signals.add("errore_applicativo")
                visit(v, depth+1)
        elif isinstance(value, list):
            for child in value[:200]:
                visit(child, depth+1)
        elif isinstance(value, str):
            if value.startswith(("JVBERi0", "data:application/pdf;base64,JVBERi0")):
                signals.add("pdf_base64")
            if UNAVAILABLE.search(value[:2000]):
                signals.add("messaggio_non_disponibile")

    visit(obj)
    return sorted(fields), sorted(tags), sorted(signals), rows


def detail(path, req, res):
    route = next((name for pattern, name in ROUTES if re.search(pattern + r"/?$", path, re.I)), None)
    if not route and not BILLING.search(path) and not re.search(r"/(?:documents?|pdf|download)(?:/|$)", path, re.I):
        if not str((res.get("content") or {}).get("mimeType", "")).lower().startswith("application/pdf"):
            return None
    method = req.get("method")
    if method == "OPTIONS":
        return {"tipo": "preflight", "operazione": route or "altra"}
    content = res.get("content") or {}
    obj, kind = json_body(content)
    fields, tags, signals, rows = inspect_body(obj)
    if kind == "non_json" and UNAVAILABLE.search(str(content.get("text", ""))[:2000]):
        signals.append("messaggio_non_disponibile")
    error = obj.get("error") if isinstance(obj, dict) else None
    internal = error.get("status") if isinstance(error, dict) else None
    if internal == 429 or res.get("status") == 429:
        signals.append("limite_richieste")
    if internal in (401, 403) or res.get("status") in (401, 403):
        signals.append("accesso_rifiutato")
    post, _ = json_body(req.get("postData") or {})
    request_fields, request_tags, _, _ = inspect_body(post)
    nested = obj.get("body") if isinstance(obj, dict) else None
    docs = nested.get("documents") if isinstance(nested, dict) else None
    if kind in ("pdf", "pdf_base64") or "pdf_base64" in signals:
        category = "pdf_rilevato"
    elif path.endswith("/document/search/bill") and isinstance(docs, list):
        category = "metadati_documento" if docs else "ricerca_vuota"
    elif kind == "markup":
        category = "pagina"
    elif rows:
        category = "righe_bollette"
    elif route:
        category = route
    else:
        category = "da_classificare"
    return dict(tipo=category, operazione=route or "altra", formato=kind,
                campi_richiesta=request_fields, campi_risposta=fields,
                utenze_riconosciute=sorted(set(tags + request_tags)),
                righe_candidate=rows, segnali=signals)


def summarize(entries, details=False):
    events = []
    for i, entry in enumerate(entries):
        try:
            req, res = entry["request"], entry["response"]
            url = urlsplit(req["url"])
            if url.scheme != "https" or not ((url.hostname or "").endswith(".windtre.it") or url.hostname == "mule-api-production.windtrelucegas.it") or url.port not in (443, None):
                continue
            if url.hostname == "apigw.windtre.it" and url.path == "/oauth2/token" and req.get("method") == "POST":
                event = refresh_event(req.get("postData", {}), res)
                if event:
                    events.append(dict(indice=i, tipo="rinnovo", **event))
            elif not url.path.startswith("/api/v0/analytics/"):
                meta = detail(url.path, req, res) if details else billing_metadata(url.path, res)
                if meta:
                    status = res.get("status")
                    meta["gateway"] = "apigw" if url.hostname == "apigw.windtre.it" else "altro_windtre"
                    if url.hostname == "mule-api-production.windtrelucegas.it":
                        meta["gateway"] = "luce_gas"
                    meta["metodo"] = req.get("method") if req.get("method") in ("POST", "GET", "OPTIONS", "HEAD") else "altro"
                    events.append(dict(indice=i, http=status if type(status) is int and 100 <= status <= 599 else None, **meta))
        except (ValueError, AttributeError, KeyError, TypeError):
            continue
    return {"modalita": "har_locale", "eventi": events,
            "rinnovi_osservati": sum(e["tipo"] == "rinnovo" for e in events)}


def energy_sso_shape(obj):
    """Check internal consistency offline. Never navigate or expose any part of the link."""
    data = obj.get("data")
    if obj.get("status") != "OK" or obj.get("errorCodes") or not isinstance(data, dict):
        return False
    token, uid, redirect = (data.get(key) for key in ("token", "id", "redirectUrl"))
    if not all(present(v) for v in (token, uid, redirect)):
        return False
    if not re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", uid):
        return False
    if not redirect.isascii() or any(ord(c) <= 32 or ord(c) == 127 for c in redirect):
        return False
    try:
        url = urlsplit(redirect)
        if (url.scheme != "https" or url.netloc != "my.windtrelucegas.it"
                or url.path != "/ac/bollette.sso" or "#" in redirect):
            return False
        fields = parse_qs(url.query, strict_parsing=True, keep_blank_values=True,
                          max_num_fields=3, errors="strict")
    except ValueError:
        return False
    return fields == {"token": [token], "uuid": [uid], "source": ["web"]}


def energy_shape(content):
    """Only allowlisted field names. Never print values, URLs or dynamic keys."""
    if not content.get("text"):
        return {"formato": "corpo_assente"}
    obj = response_json(content)
    if not obj:
        return {"formato": "non_classificabile"}
    allowed = ("data", "body", "result", "url", "redirectUrl", "redirectUri",
               "link", "token", "id", "mToken", "expires_in", "status", "error")
    paths = []
    def visit(value, prefix, depth):
        if depth > 3 or not isinstance(value, dict):
            return
        for key in allowed:
            if key in value:
                paths.append(prefix + key)
                visit(value[key], prefix + key + ".", depth + 1)
    visit(obj, "", 0)
    return {"formato": "json", "campi": paths, "sso_coerente": energy_sso_shape(obj)}


def renewal_summary(entries):
    """Observe stages in order. A successful account refresh never proves energy renewal."""
    stages = []
    gateway = "apigw.windtre.it"
    energy = "mule-api-production.windtrelucegas.it"
    routes = {
        (gateway, "POST", "/oauth2/token"): "oauth",
        (gateway, "GET", "/api/v1/ch/auth/capabilities/account"): "account",
        (gateway, "POST", "/api/v2/customer/partner/store/W3_ENERGY_BILLS"): "bollette",
        (energy, "POST", "/clientadobe/api/v1/customer"): "cliente",
        (energy, "POST", "/clientadobe/api/v1/customer/contract"): "forniture",
    }
    for i, entry in enumerate(entries):
        try:
            req, res = entry["request"], entry["response"]
            url = urlsplit(req["url"])
            if url.scheme != "https" or url.port not in (443, None):
                continue
            stage = routes.get((url.hostname, req["method"], url.path))
            status = res.get("status")
            if not stage or type(status) is not int or not 100 <= status <= 599:
                continue
            content = res.get("content", {})
            item = dict(indice=i, fase=stage, http=status)
            if stage == "oauth":
                event = refresh_event(req.get("postData", {}), res)
                if not event:
                    continue
                item.update(event)
            elif stage == "bollette":
                item.update(energy_shape(content))
            elif stage in ("cliente", "forniture"):
                obj = response_json(content)
                error = obj.get("error")
                if isinstance(error, dict) and str(error.get("status")) in ("401", "403", "429"):
                    item["errore_interno"] = int(error["status"])
                contracts = (obj.get("body") or {}).get("contracts")
                if stage == "forniture" and isinstance(contracts, list):
                    item["numero"] = len(contracts)
            stages.append(item)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            continue
    return {"eventi": stages,
            "rotazione_osservata": any(s.get("rotazione") == "cambiato"
                                       and s.get("esito") == "access_token_restituito" for s in stages),
            "risposta_bollette_json": any(s.get("formato") == "json" for s in stages),
            "sso_osservato": any(s.get("sso_coerente") and s["http"] == 200 for s in stages),
            "rinnovo_energia": "non_dimostrato"}


def main():
    parser = argparse.ArgumentParser(description="Analisi locale WINDTRE senza richieste di rete")
    parser.add_argument("har", type=Path)
    parser.add_argument("--dettagli", action="store_true", help="Distingue risposte JSON, preflight, pagine e documenti")
    parser.add_argument("--rinnovo", action="store_true", help="Verifica OAuth e passaggio a Bollette senza stampare valori")
    parser.add_argument("--risposta-bollette", action="store_true", help="Analizza solo il JSON della risposta W3_ENERGY_BILLS")
    args = parser.parse_args()
    try:
        path = args.har.expanduser()
        if not path.is_file() or path.stat().st_size > 250_000_000:
            raise ValueError
        if args.risposta_bollette:
            if path.stat().st_size > 256_000:
                raise ValueError
            print(json.dumps(energy_shape({"text": path.read_text(encoding="utf-8-sig")}), indent=2))
            return
        entries = json.loads(path.read_text(encoding="utf-8-sig"))["log"]["entries"]
        if not isinstance(entries, list):
            raise ValueError
        result = renewal_summary(entries) if args.rinnovo else summarize(entries, details=args.dettagli)
        print(json.dumps(result, indent=2))
    except (ValueError, OSError, TypeError, KeyError, RecursionError):
        parser.exit(2, "HAR non leggibile o incompleto. Nessun dato inviato.\n")


if __name__ == "__main__":
    main()
