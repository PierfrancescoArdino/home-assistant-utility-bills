"""Analyze an owner's local MyAQP HAR. No requests, session export or URL logging."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

if __package__:
    from .aqp_har_riepilogo import SESSION_FIELDS, body_object, unpack_json
else:
    from aqp_har_riepilogo import SESSION_FIELDS, body_object, unpack_json

LABELS = {
    "verifyrecaptcha": "captcha", "loginuser": "login", "isloggedin": "controllo",
    "getcustomercontractslist": "forniture", "getestrattoconto": "storico",
    "createrequestgetdocumentofattura": "pdf", "logout": "logout",
    "refreshsession": "possibile_rinnovo", "renewsession": "possibile_rinnovo",
    "extendsession": "possibile_rinnovo", "keepalive": "possibile_keepalive",
    "getsessiontimeout": "controllo_durata", "checksession": "controllo",
}


def stamp(item):
    try:
        dt = datetime.fromisoformat(item.get("startedDateTime", "").replace("Z", "+00:00"))
        return dt.timestamp() if dt.tzinfo else None
    except (ValueError, AttributeError, OSError, OverflowError):
        return None


def expiry_keys(obj, depth=0):
    if depth > 6:
        return set()
    keys = set()
    if isinstance(obj, dict):
        for key, value in obj.items():
            name = re.sub("[^a-z]", "", key.lower())
            if name in SESSION_FIELDS:
                keys.add(name)
            if key == "returnValue":
                value = unpack_json(value)
            keys.update(expiry_keys(value, depth + 1))
    elif isinstance(obj, list):
        for child in obj[:10]:
            keys.update(expiry_keys(child, depth + 1))
    return keys


def timeline(entries):
    events, stamps, reads = [], [], []
    for index, item in enumerate(entries, 1):
        req = item.get("request", {})
        url = urlsplit(req.get("url", ""))
        if (url.scheme != "https" or url.hostname not in {"my.aqp.it", "www.my.aqp.it"}
                or url.username is not None or url.port not in (443, None)
                or req.get("method") not in {"GET", "POST"}):
            continue
        path = url.path.lower().rstrip("/")
        reply = item.get("response", {})
        status = reply.get("status")
        if type(status) is not int or not 100 <= status <= 599:
            status = None
        label = None
        fields = set()
        verified = False
        if path.endswith("/secur/frontdoor.jsp"):
            label = "frontdoor"
        elif path.endswith("/oauth2/authorize"):
            label = "oauth_authorize"
        elif path.endswith("/oauth2/token"):
            label = "oauth_token"
        elif path.endswith("/apex/execute") and req.get("method") == "POST":
            body = body_object(req.get("postData") or {}) or {}
            label = LABELS.get(str(body.get("method", "")).lower())
            if label != "pdf":
                payload = body_object(reply.get("content") or {}) or {}
                fields = expiry_keys(payload)
                if label == "forniture" and status == 200 and payload.get("success", True) is True:
                    rows = unpack_json(payload.get("returnValue"))
                    verified = isinstance(rows, list) and bool(rows) and all(
                        isinstance(row, dict) and bool(row.get("AQP_Numero_Contratto__c"))
                        for row in rows)
        elif path.rsplit("/", 1)[-1] in {"keepalive", "keepalive.jsp", "heartbeat"}:
            label = "possibile_keepalive"
        if not (label or fields or status in (401, 403)):
            continue
        at = stamp(item)
        if at is not None:
            stamps.append(at)
        event = dict(indice=index, evento=label or "altro", http=status)
        if fields:
            event["campi_durata"] = sorted(fields)
        if label == "forniture":
            event["dati_presenti"] = verified
            if verified and at is not None:
                reads.append(at)
        events.append((at, event))
    start = min(stamps, default=None)
    for at, event in events:
        event["secondi"] = round(at - start, 1) if at is not None else None
    return dict(eventi=[event for _, event in events],
                intervallo_letture_forniture_s=round(max(reads)-min(reads), 1) if len(reads)>1 else None,
                rinnovo="non_dimostrato")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("har", type=Path)
    args = parser.parse_args()
    try:
        if args.har.stat().st_size > 250_000_000:
            raise ValueError()
        entries = json.loads(args.har.read_text(encoding="utf-8-sig"))["log"]["entries"]
        if not isinstance(entries, list):
            raise ValueError()
        report = timeline(entries)
    except Exception:
        parser.exit(1, "Cattura non leggibile. Verifica il file HAR locale (massimo 250 MB).\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
