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


def summarize(entries):
    events = []
    for i, entry in enumerate(entries):
        try:
            req, res = entry["request"], entry["response"]
            url = urlsplit(req["url"])
            if url.scheme != "https" or not (url.hostname or "").endswith(".windtre.it") or url.port not in (443, None):
                continue
            if url.hostname == "apigw.windtre.it" and url.path == "/oauth2/token" and req.get("method") == "POST":
                event = refresh_event(req.get("postData", {}), res)
                if event:
                    events.append(dict(indice=i, tipo="rinnovo", **event))
            elif not url.path.startswith("/api/v0/analytics/"):
                meta = billing_metadata(url.path, res)
                if meta:
                    status = res.get("status")
                    meta["gateway"] = "apigw" if url.hostname == "apigw.windtre.it" else "altro_windtre"
                    meta["metodo"] = req.get("method") if req.get("method") in ("POST", "GET") else "altro"
                    events.append(dict(indice=i, http=status if type(status) is int and 100 <= status <= 599 else None, **meta))
        except (ValueError, AttributeError, KeyError, TypeError):
            continue
    return {"modalita": "har_locale", "eventi": events,
            "rinnovi_osservati": sum(e["tipo"] == "rinnovo" for e in events)}


def main():
    parser = argparse.ArgumentParser(description="Analisi locale WINDTRE senza richieste di rete")
    parser.add_argument("har", type=Path)
    args = parser.parse_args()
    try:
        path = args.har.expanduser()
        if not path.is_file() or path.stat().st_size > 250_000_000:
            raise ValueError
        entries = json.loads(path.read_text(encoding="utf-8-sig"))["log"]["entries"]
        if not isinstance(entries, list):
            raise ValueError
        print(json.dumps(summarize(entries), indent=2))
    except (ValueError, OSError, TypeError, KeyError, RecursionError):
        parser.exit(2, "HAR non leggibile o incompleto. Nessun dato inviato.\n")


if __name__ == "__main__":
    main()
