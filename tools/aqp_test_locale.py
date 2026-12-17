"""Offline smoke test for an owner's MyAQP HAR. No HTTP, ledger or PDF writes."""
import argparse
import base64
from io import BytesIO
import json
import logging
from pathlib import Path
import re
import sys
import types
from urllib.parse import urlsplit
import warnings

try:
    from pypdf import PdfReader
    package = types.ModuleType("_aqp_local")
    package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/utility_bills")]
    sys.modules[package.__name__] = package
    from _aqp_local import aqp_portal as portal, parsers
except ImportError:
    raise SystemExit("Dipendenze mancanti. Installa requirements-dev.txt nell'ambiente virtuale.") from None


def response_body(entry):
    content = entry["response"].get("content", {})
    data = content.get("text", "")
    if not isinstance(data, str) or len(data) > 30_000_000:
        raise ValueError()
    return base64.b64decode(data, validate=True) if content.get("encoding") == "base64" else data


def kind(obj):
    return {dict: "oggetto", list: "lista", str: "testo", bool: "booleano",
            type(None): "nullo", int: "numero", float: "numero"}.get(type(obj), "altro")


def access_shape(entry):
    # No request bodies, cookie values, redirect URLs or response values in the report.
    result = {"http": entry["response"].get("status")}
    if type(result["http"]) is not int or not 100 <= result["http"] <= 599:
        result["http"] = None
    try:
        data = json.loads(response_body(entry))
        if not isinstance(data, dict):
            return result
        value = data.get("returnValue")
        result["returnValue"] = kind(value)
        if isinstance(value, str) and value.lstrip().startswith(("{", "[")):
            value = json.loads(value)
            result["json_interno"] = kind(value)
        for label, obj in (("esterno", data), ("interno", value)):
            if isinstance(obj, dict) and "success" in obj:
                flag = obj["success"]
                result["success_" + label] = flag if type(flag) is bool else kind(flag)
    except (ValueError, RecursionError):
        result["json"] = "non leggibile"
    return result


def inspect_pdf(pdf):
    result = {"pdf": "decodificato"}
    reader = PdfReader(BytesIO(pdf))
    page = reader.pages[0]
    for mode in ("layout", "plain"):
        text = page.extract_text(extraction_mode=mode) or ""
        labels = []
        for label, pattern in (
            ("formato_attuale", r"Fattura n\.\s*\d+"),
            ("numero_con_simbolo", r"(?:fattura|bolletta)\s*n[°º]\s*\d+"),
            ("numero_esteso", r"(?:fattura|bolletta)\s*(?:numero|num\.?|n\.?)\s*:?\s*\d+"),
            ("numero_con_separatore", r"(?:fattura|bolletta)\s*(?:numero|num\.?|n[.°º]?)\s*:?\s*\d+[-/]\d+"),
            ("etichetta_fattura", r"\bfattura\b"),
            ("etichetta_bolletta", r"\bbolletta\b"),
        ):
            if re.search(pattern, text, re.I):
                labels.append(label)
        result[mode] = labels
    result["contratto"] = bool(parsers.extract_contract("aqp", "water", pdf))
    try:
        record = parsers.parse_pdf(pdf)
    except ValueError:
        result["parser"] = "da_verificare"
    else:
        result["parser"] = "aqp" if record["provider"] == "aqp" else "altro"
    return result


def run(entries, login, download):
    def entry_at(index):
        if not 1 <= index <= len(entries):
            raise ValueError()
        entry = entries[index - 1]
        request = entry["request"]
        if (request.get("method") != "POST" or
                urlsplit(request["url"])._replace(query="", fragment="").geturl() != portal.ENDPOINT):
            raise ValueError()
        return entry

    result = {"risposta_accesso": access_shape(entry_at(login))}
    entry = entry_at(download)
    if entry["response"].get("status") != 200:
        return dict(result, pdf="risposta_http_non_valida")
    try:
        pdf = portal._document(portal._result(response_body(entry)), portal.MAX_PDF)
    except ValueError:
        return dict(result, pdf="formato_risposta_non_riconosciuto")
    try:
        return dict(result, **inspect_pdf(pdf))
    except Exception:
        return dict(result, pdf="testo_non_leggibile")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("har", type=Path)
    parser.add_argument("--accesso", type=int, required=True)
    parser.add_argument("--pdf", type=int, required=True)
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    try:
        entries = json.loads(args.har.read_text(encoding="utf-8-sig"))["log"]["entries"]
        print(json.dumps(run(entries, args.accesso, args.pdf), ensure_ascii=False))
    except Exception:
        parser.exit(1, "Verifica file HAR e posizioni delle richieste MyAQP.\n")
