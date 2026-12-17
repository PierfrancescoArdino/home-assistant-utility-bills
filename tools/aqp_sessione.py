"""Verifica MyAQP nel browser locale o su un HAR. Non ripete richieste registrate."""
import argparse
import json
import logging
import os
from pathlib import Path
import shutil
import time
from urllib.parse import urlsplit

if __package__:
    from .aqp_test_locale import portal, response_body
    from .aqp_har_riepilogo import LOGIN_METHODS, body_object
    from .myaqp import PORTAL, save_pdf
else:
    from aqp_test_locale import portal, response_body
    from aqp_har_riepilogo import LOGIN_METHODS, body_object
    from myaqp import PORTAL, save_pdf

from _aqp_local.aqp_schema import BillingSchema, SUPPLIES, HISTORY, PDF
from _aqp_local.portals import validate_document
from _aqp_local.supplies import normalize_contract


def endpoint(url):
    return urlsplit(url)._replace(query="", fragment="").geturl() == portal.ENDPOINT


class Check:
    def __init__(self):
        self.report = {"http": {}, "forniture": 0, "righe": 0, "pdf_verificati": 0}
        self.schema = None
        self.bills = {}
        self.pdf = None

    def observe(self, body, status, read):
        method = (body or {}).get("method")
        if method not in (*LOGIN_METHODS, SUPPLIES, HISTORY, PDF):
            return
        self.report["http"][method] = status
        if method in LOGIN_METHODS:
            return  # Never read login responses or retain login parameters.
        self.pdf = None
        if method == SUPPLIES:
            self.schema = None
            self.bills.clear()
            self.report.update(forniture=0, righe=0)
        if method == HISTORY:
            self.bills.clear()
            self.report["righe"] = 0
        self.report["fase"] = method
        if status != 200:
            self.report["esito"] = "accesso_richiesto" if status in (401, 403) else "errore_http"
            return
        try:
            self.check(method, body, read)
        except Exception:
            self.report["esito"] = "verifica_fallita"

    def check(self, method, body, read):
        params = body["params"]
        cls = body["classname"]
        if method == SUPPLIES:
            schema = BillingSchema(params["accountId"], {method: cls})
            expected = schema.supplies_request()
        else:
            schema = self.schema
            schema.classes[method] = cls
            if method == HISTORY:
                expected = schema.bills_request(normalize_contract(params["numeroContratto"]), None)
            else:
                bill = self.bills[normalize_contract(params["contratto"]), str(params["fattura"])]
                expected = schema.document_request(bill)
        if any(body.get(k, False) != v for k, v in expected.items()):
            self.report["esito"] = "parametri_diversi"
            return
        raw = read()
        if len(raw) > (21_000_000 if method == PDF else portal.LIST_LIMIT):
            raise ValueError()
        result = portal._result(raw)
        if method == SUPPLIES:
            supplies = schema.supplies(result)
            if not supplies:
                raise ValueError()
            self.schema = schema
            self.report.update(forniture=len(supplies), esito="forniture_verificate")
        elif method == HISTORY:
            bills, _ = schema.page(result)
            self.bills = {(b.contract, b.number): b for b in bills}
            self.report.update(righe=len(bills), esito="storico_verificato")
        else:
            pdf = portal._document(result, portal.MAX_PDF)
            validate_document("aqp", bill, pdf)
            self.pdf = pdf
            self.report["pdf_verificati"] += 1
            self.report["esito"] = "contratto_e_numero_pdf_verificati"

    def finished(self, request):
        if request.method != "POST" or not endpoint(request.url):
            return
        try:
            body = body_object({"text": request.post_data})
            response = request.response()
            self.observe(body, response.status, response.body)
        except Exception:
            self.report["lettura_incompleta"] = True


def offline(path, indices):
    if path.stat().st_size > 250_000_000:
        raise ValueError()
    entries = json.loads(path.read_text(encoding="utf-8-sig"))["log"]["entries"]
    if not 1 <= indices[0] < indices[1] < indices[2] <= len(entries):
        raise ValueError()
    check = Check()
    for i, entry in enumerate(entries, 1):
        req = entry["request"]
        if req["method"] != "POST" or not endpoint(req["url"]):
            continue
        body = body_object(req.get("postData") or {})
        if body and (body.get("method") in LOGIN_METHODS or i in indices):
            check.observe(body, entry["response"]["status"], lambda: response_body(entry))
    return check


def visit(pw, profile, restart=False, executable=None):
    check = Check()
    if not executable and not Path(pw.chromium.executable_path).is_file():
        executable = shutil.which("chromium") or shutil.which("google-chrome")
    context = pw.chromium.launch_persistent_context(profile / "browser", headless=restart,
                                                   executable_path=executable)
    try:
        context.on("requestfinished", check.finished)
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(PORTAL, wait_until="domcontentloaded", timeout=45000)
        deadline = time.monotonic() + (35 if restart else 300)
        while time.monotonic() < deadline and context.pages:
            if (restart and check.schema) or check.pdf:
                break
            context.pages[0].wait_for_timeout(250)
    finally:
        context.close()
    return check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--har", type=Path)
    parser.add_argument("--indici", type=int, nargs=3, default=[109, 116, 143])
    parser.add_argument("--profile", type=Path, default=Path.home() / "myaqp-private")
    parser.add_argument("--inbox", type=Path, help="Cartella myaqp già montata, solo per la prova dal vivo")
    parser.add_argument("--chromium", help="Percorso del binario Chromium di sistema")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    if args.inbox and (args.har or args.inbox.name != "myaqp" or not args.inbox.is_dir()
                       or args.inbox.is_symlink()):
        parser.error("Usa una cartella myaqp esistente e montata, solo in modalità live.")
    if args.har:
        check = offline(args.har, args.indici)
        print(json.dumps({"offline": check.report}, indent=2))
        return int(not check.pdf)
    from playwright.sync_api import sync_playwright
    args.profile.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.profile.is_symlink() or args.profile.stat().st_mode & 0o077:
        parser.error("Usa una directory privata con permessi 700.")
    print("Accedi su MyAQP, apri lo storico e scarica una fattura entro 5 minuti. "
          "Lascia che il programma chiuda il browser.", flush=True)
    with sync_playwright() as pw:
        check = visit(pw, args.profile, executable=args.chromium)
        print(json.dumps({"live": check.report}, indent=2), flush=True)
        if not check.pdf:
            return 1
        if args.inbox:
            saved = save_pdf(args.inbox, check.pdf)
            print("PDF depositato" if saved else "PDF già presente")
        again = visit(pw, args.profile, True, args.chromium)
        same = bool(again.schema and again.schema.records == check.schema.records)
        verified = same and "loginUser" not in again.report["http"]
        print(json.dumps({"riapertura": again.report, "accesso_senza_login_verificato": verified}, indent=2))
        return 0 if verified else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ImportError:
        raise SystemExit("Installa Playwright con python -m pip install playwright.") from None
    except Exception:
        raise SystemExit("Prova interrotta. Verifica dipendenze, profilo libero, rete e percorsi.") from None
