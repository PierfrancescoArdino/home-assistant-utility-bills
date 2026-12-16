"""Read-only, local schema discovery during ordinary My Edison browsing.

Reports only fixed field labels and structural counts. Does not export raw
responses, URLs, request bodies, authentication state or identifiers.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from edison import HOST, on_portal, auth_required, interactive_input, write_json
from edison_schema import key_label, kind

MAX_BODY = 2_000_000
MAX_TOTAL = 16_000_000
MAX_RESPONSES = 150
MAX_SHAPES = 80
SKIP = re.compile(r"auth|login|logout|oauth|token|password|captcha|session|profile|profilo|clienti|credential", re.I)
BILL_IDS = set("numerobolletta numerofattura billnumber invoicenumber invoiceid billid numerodocumento codicedocumento iddocumento idbolletta idfattura codicebolletta codicefattura".split())
AMOUNTS = set("amount total totale importo importototale totalamount amountdue importodocumento importobolletta importofattura importodapagare importopagato importoresiduo importocomplessivo importototaledocumento totalecomplessivo totalebolletta totalefattura".split())
DATES = set("date dataemissione issuedate emissiondate duedate datascadenza scadenza startdate enddate periodstart periodend datainizio datafine datainizioperiodo datafineperiodo datadocumento datafattura databolletta dataemissionefattura dataemissionedocumento datascadenzapagamento datafinecompetenza datainiziocompetenza periodofatturazione periododicompetenza datainiziofatturazione datafinefatturazione".split())
BILL_PATHS = set("bills bill invoices invoice bollette bolletta fatture fattura elencobollette elencofatture storicobollette storicofatture storicopagamenti".split())


def array_shapes(payload):
    """Return bounded array-of-object shapes, never literal field values."""
    shapes = []
    visited = 0

    def walk(value, path, depth):
        nonlocal visited
        if depth > 10 or visited >= 20000 or len(shapes) >= MAX_SHAPES:
            return
        visited += 1
        if isinstance(value, dict):
            for key, child in value.items():
                walk(child, path + (key_label(key),), depth + 1)
        elif isinstance(value, list):
            rows = [row for row in value[:200] if isinstance(row, dict)]
            if rows:
                types = {}
                for row in rows:
                    for key, item in row.items():
                        types.setdefault(key_label(key), set()).add(kind(item))
                keys = set(types)
                candidate = bool(
                    (keys & BILL_IDS and (keys & AMOUNTS or keys & DATES))
                    or (keys & AMOUNTS and keys & DATES)
                    or (set(path) & BILL_PATHS and (keys & AMOUNTS or keys & DATES))
                )
                shapes.append({
                    "path": ".".join(path),
                    "fields": {key: sorted(values) for key, values in sorted(types.items())},
                    "invoice_candidate": candidate,
                    "contract_candidate": "codicecontratto" in keys and bool(keys & {"pod", "pdr"}),
                    "sampled_rows": len(rows),
                })
            for child in value[:40]:
                if isinstance(child, (dict, list)):
                    walk(child, path + ("[]",), depth + 1)

    walk(payload, ("$",), 0)
    return shapes


class Discovery:
    def __init__(self):
        self.network = Counter()
        self.shapes = {}
        self.bytes = 0
        self.responses = 0
        self.denied = False
        self.skipped = 0

    def response(self, request):
        if request.method != "GET" or request.resource_type not in ("xhr", "fetch"):
            return
        if not on_portal(request.url):
            return
        response = request.response()
        if response is None or not on_portal(response.url):
            return
        if response.status in (401, 403, 429):
            self.denied = True
            return
        if SKIP.search(urlsplit(request.url).path) or SKIP.search(urlsplit(response.url).path):
            return
        if response.status != 200 or "json" not in response.headers.get("content-type", "").lower():
            return
        if self.denied or self.responses >= MAX_RESPONSES or self.bytes >= MAX_TOTAL:
            self.skipped += 1
            return
        try:
            if int(response.headers.get("content-length", "0")) > MAX_BODY:
                self.skipped += 1
                return
            raw = response.body()
            if len(raw) > MAX_BODY or self.bytes + len(raw) > MAX_TOTAL:
                self.skipped += 1
                return
            self.bytes += len(raw)
            self.responses += 1
            payload = json.loads(raw)
            self.network[kind(payload)] += 1
            seen = set()
            for shape in array_shapes(payload):
                rows = shape.pop("sampled_rows")
                fingerprint = json.dumps(shape, sort_keys=True)
                if fingerprint not in self.shapes:
                    if len(self.shapes) >= MAX_SHAPES:
                        self.skipped += 1
                        continue
                    self.shapes[fingerprint] = {**shape, "responses": 0, "max_sampled_rows": 0}
                group = self.shapes[fingerprint]
                if fingerprint not in seen:
                    group["responses"] += 1
                    seen.add(fingerprint)
                group["max_sampled_rows"] = max(group["max_sampled_rows"], rows)
        except (ValueError, RecursionError, RuntimeError):
            self.skipped += 1
        except Exception:
            self.skipped += 1

    def report(self):
        shapes = sorted(self.shapes.values(), key=lambda s: (
            not s["invoice_candidate"], not s["contract_candidate"], s["path"]))
        return {
            "state": "auth_required" if self.denied else ("ok" if self.responses else "no_data"),
            "json_responses": self.responses,
            "root_types": dict(self.network),
            "skipped": self.skipped,
            "invoice_candidate_shapes": sum(s["invoice_candidate"] for s in shapes),
            "shapes": shapes,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--executable")
    args = parser.parse_args()
    from playwright.sync_api import sync_playwright
    discovery = Discovery()
    with sync_playwright() as pw:
        kwargs = {"headless": False, "accept_downloads": False}
        if args.executable:
            kwargs["executable_path"] = args.executable
        context = pw.chromium.launch_persistent_context(args.profile, **kwargs)
        try:
            context.on("requestfinished", discovery.response)
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(f"https://{HOST}/my-edison/e-wallet", wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(2000)
            if not discovery.denied and not auth_required(page):
                interactive_input(context, "Attendi la lista delle bollette. Seleziona le forniture disponibili tramite la normale interfaccia e apri una bolletta nello storico, senza scaricare o pagare. Premi Invio quando hai finito: ")
                page.wait_for_timeout(2000)
            if auth_required(page):
                discovery.denied = True
        finally:
            context.close()
    report = discovery.report()
    write_json(args.data_dir / "data-discovery.json", report)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["state"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
