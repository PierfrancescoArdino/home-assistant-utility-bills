"""Synchronize one verified MyAQP contract with the Utility Bills PDF inbox."""
import argparse
import hashlib
import json
import logging
import os
import time
from pathlib import Path
from urllib.parse import urlsplit, parse_qsl

if __package__:
    from . import aqp_sessione as aqp
    from .myaqp import atomic, profile_path, save_pdf
else:
    import aqp_sessione as aqp
    from myaqp import atomic, profile_path, save_pdf


def digest(*values):
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def validate_history(url):
    parts = urlsplit(url)
    if (not aqp.official(url) or parts.fragment or len(url) > 2048
            or any(term in parts.path.lower() for term in ("login", "frontdoor", "oauth", "logout"))
            or any(any(term in key.lower() for term in ("token", "session", "auth", "sid", "password",
                                                         "signature", "secret", "code", "redirect"))
                   for key, _ in parse_qsl(parts.query, keep_blank_values=True))):
        raise ValueError("Invalid history URL")
    return url


def binding(check):
    contracts = {key[0] for key in check.bills}
    if len(contracts) != 1:
        raise ValueError("Ambiguous contract")
    contract = contracts.pop()
    return digest(contract, check.schema.records[contract])


def configure(path, check):
    if not check.pdf or check.pdf_key not in check.bills:
        raise ValueError("Unverified PDF")
    account = binding(check)
    if path.exists():
        config = json.loads(path.read_text())
        if config["binding"] != account:
            raise ValueError("Wrong contract")
    else:
        config = dict(binding=account, seen=sorted(digest(*key) for key in check.bills
                                                   if key != check.pdf_key))
    config["history"] = validate_history(check.history_url)
    atomic(path, json.dumps(config).encode())


def deliver(page, check, config, path, inbox):
    if binding(check) != config["binding"]:
        return {"state":"check_layout", "esito":"contratto_diverso"}
    seen = set(config["seen"])
    pending = [key for key in check.bills if digest(*key) not in seen]
    report = dict(state="ok", righe=len(check.bills), da_elaborare=len(pending), depositati=0)
    if not pending:
        return report
    # Limit each run to a single original. Advance only after a successful handoff.
    chosen = pending[0]
    first = aqp.Check()
    first.schema = check.schema
    first.bills = dict(check.bills)
    first.pdf_key = chosen
    outcome = aqp.download_invoice(page, check, first)
    if (outcome != "pdf_verificato_senza_login" or check.pdf_key != chosen or not check.pdf
            or binding(check) != config["binding"]):
        return dict(report, state="check_layout", esito=outcome)
    report["pdf_verificati"] = 1
    if inbox is not None:
        report["depositati"] = int(save_pdf(inbox, check.pdf))
        seen.add(digest(*chosen))
        atomic(path, json.dumps(dict(config, seen=sorted(seen))).encode())
        report["da_elaborare"] -= 1
    return report


def scan(page, config, path, inbox):
    check = aqp.Check()
    page.on("response", check.response)
    page.on("download", check.downloaded)
    for url, ready in ((aqp.PORTAL, lambda: check.schema),
                       (validate_history(config["history"]), lambda: check.bills)):
        check.bills.clear()
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        if not aqp.wait_for_data(page, check, ready, 25):
            login = aqp.login_visible([page]) or check.report.get("esito") == "accesso_richiesto"
            return {"state":"auth_required" if login else "check_layout"}
        if not aqp.official(page.url) or "loginUser" in check.report["http"]:
            return {"state":"auth_required"}
    return deliver(page, check, config, path, inbox)


def run(pw, args, path):
    config = json.loads(path.read_text())
    browser = pw.chromium.launch_persistent_context(args.profile / "browser",
        headless=True, executable_path=args.chromium)
    try:
        return scan(aqp.portal_page(browser), config, path, args.inbox)
    finally:
        browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["setup","check","sync"])
    parser.add_argument("--profile", required=True, type=profile_path)
    parser.add_argument("--chromium")
    parser.add_argument("--inbox", type=Path)
    parser.add_argument("--interval", type=int, default=0, help="Minutes, zero for one run")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    if args.command == "sync":
        if not args.inbox or args.inbox.name != "myaqp" or args.inbox.is_symlink() or not args.inbox.is_dir():
            parser.error("Indica la cartella myaqp già montata con --inbox.")
        if args.interval < 0:
            parser.error("Intervallo non valido")
    elif args.inbox or args.interval:
        parser.error("--inbox e --interval richiedono sync")
    args.profile.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.profile.is_symlink() or args.profile.stat().st_mode & 0o077:
        parser.error("Usa una directory privata con permessi 700.")
    path = args.profile / "aqp-verified.json"
    if path.is_symlink() or (args.command != "setup" and not path.is_file()):
        parser.error("Verifica il profilo e completa setup.")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        if args.command == "setup":
            check = aqp.Check()
            if aqp.run_sync_test(pw, args.profile, args.chromium, False, check):
                return 1
            configure(path, check)
            print("Fornitura configurata. Nessun PDF depositato.", flush=True)
            return 0
        while True:
            try:
                report = run(pw, args, path)
            except Exception as exc:
                report = dict(state="error", errore=aqp.error_kind(exc))
            print(json.dumps(report), flush=True)
            if args.inbox:
                atomic(args.inbox / "portal-status.json",
                       json.dumps(dict(state=report["state"], checked=time.time())).encode())
            if not args.interval or report["state"] != "ok":
                return 0 if report["state"] == "ok" else 1
            time.sleep(args.interval * 60)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps(aqp.failure_report(exc)))
        raise SystemExit(1) from None
