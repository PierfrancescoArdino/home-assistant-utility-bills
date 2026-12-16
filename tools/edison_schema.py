"""Summarize locally captured Edison JSON without exporting values or unknown keys.

No network calls, browser access, credentials, or raw response output.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re

CATEGORIES = ("contracts", "bills", "consumption", "readings", "payments")
MAX_BYTES = 32_000_000
MAX_DEPTH = 10
MAX_NODES = 200_000
# Only fixed, reviewed schema vocabulary can leave this tool. Unknown keys
# (including dynamic account identifiers) collapse to a placeholder.
FIELDS = """
data result results response payload content body items list values records
contracts contract contratti contratto codicecontratto contractcode contractid
supplies supply forniture fornitura codicefornitura supplycode supplyid
pod pdr commodity commoditytype servicetype tipo servizio tipofornitura
status stato statuscode statocontratto active attivo enabled
bills bill invoices invoice bollette bolletta fatture fattura
id numero numerobolletta numerofattura billnumber invoicenumber invoiceid billid
codice codicebolletta codicefattura date dataemissione issuedate emissiondate
duedate datascadenza scadenza startdate enddate periodstart periodend
datainizio datafine datainizioperiodo datafineperiodo period periodo competenza
amount total totale importo importototale totalamount amountdue currency valuta
paid pagato paymentstatus statopagamento paymentdate datapagamento
consumption consumptions consumo consumi quantity quantita unit unita
unitofmeasure unitamisura kwh smc value valore
readings reading letture lettura readingdate datalettura readingtype tipolet
meter meterid matricola contatore estimated actual stimato effettivo
payments payment pagamenti pagamento
energy energia transport trasporto taxes imposte vat iva charges oneri
page pageindex pagesize totalpages totalcount count size offset limit
documents document documenti documento pdf synthetic detailed sintetica dettagliata
esito messaggio error errore codiceerrore codiceesito risposta elenco dettaglio
elencobollette elencofatture storicobollette storicofatture storicopagamenti
numerodocumento codicedocumento iddocumento idbolletta idfattura numeroavviso
importodocumento importobolletta importofattura importodapagare importopagato importoresiduo
importocomplessivo importototaledocumento totalecomplessivo totalebolletta totalefattura
 datadocumento datafattura databolletta dataemissionefattura dataemissionedocumento
 datascadenzapagamento datafinecompetenza datainiziocompetenza dal al
 periodofatturazione periododicompetenza datainiziofatturazione datafinefatturazione
 consumofatturato consumototale totalconsumption statofattura statobolletta saldato
""".split()
KNOWN = {word.lower(): word for word in FIELDS}


def key_label(key):
    # No arbitrary key names, URL fragments, identifiers or secret field names.
    normalized = re.sub(r"[_\- ]", "", str(key)).lower()
    return KNOWN.get(normalized, "<other-key>")


def kind(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, (int, float)):
        return "number"
    return "string"


def summarize(records):
    if not isinstance(records, dict):
        raise ValueError("Expected capture object")
    result = {}
    for category in CATEGORIES:
        if category not in records:
            continue
        responses = records[category]
        if not isinstance(responses, list):
            continue
        fields = {}
        visited = 0
        truncated = False

        def walk(value, path, depth):
            nonlocal visited, truncated
            if depth > MAX_DEPTH or visited >= MAX_NODES:
                truncated = True
                return
            visited += 1
            fields.setdefault(path, Counter())[kind(value)] += 1
            if isinstance(value, dict):
                for key, child in value.items():
                    walk(child, path + "." + key_label(key), depth + 1)
                    if visited >= MAX_NODES:
                        truncated = True
                        break
            elif isinstance(value, list):
                for child in value:
                    walk(child, path + "[]", depth + 1)
                    if visited >= MAX_NODES:
                        truncated = True
                        break

        for response in responses:
            walk(response, "$", 0)
            if visited >= MAX_NODES:
                truncated = True
                break
        result[category] = {
            "responses": len(responses),
            "fields": {path: dict(counts) for path, counts in sorted(fields.items())},
            "truncated": truncated,
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    args = parser.parse_args()
    output = {}
    for filename in ("last-capture.json", "partial-capture.json"):
        path = args.data_dir / filename
        if not path.is_file():
            continue
        if path.stat().st_size > MAX_BYTES:
            output[filename] = {"error": "capture_too_large"}
            continue
        try:
            output[filename] = summarize(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, RecursionError):
            output[filename] = {"error": "invalid_capture"}
    print(json.dumps(output, indent=2, ensure_ascii=False))
    return 0 if output else 1


if __name__ == "__main__":
    raise SystemExit(main())
