"""Local MyAQP diagnostic with manual sign-in and read-only HTTP.

Optional independent-client experiment is limited to the owner's newly authorized
session on the same origin. Optional one-shot state is encrypted locally.
No HAR or automatic login.
Only counts, booleans and fixed diagnostic codes are printed.
"""
import argparse
import asyncio
import getpass
import json
from email.utils import formatdate
from http.cookies import SimpleCookie
import logging
import time
from urllib.parse import parse_qs, urlsplit

import aiohttp
from yarl import URL

if __package__:
    from .aqp_test_locale import portal
else:
    from aqp_test_locale import portal
from _aqp_local.aqp_schema import BillingSchema, SUPPLIES, HISTORY, PDF
from _aqp_local.portals import validate_document
from _aqp_local.supplies import normalize_contract
if __package__:
    from . import aqp_probe_store as store
else:
    import aqp_probe_store as store

HOME = "https://my.aqp.it/"
LOGIN = HOME + "login"
TIMEOUT = 15_000


def authenticated_apex(url):
    try:
        parts = urlsplit(url)
        return (parts._replace(query="", fragment="").geturl() == portal.ENDPOINT
                and parse_qs(parts.query) == {
                    "language": ["it"], "asGuest": ["false"], "htmlEncode": ["false"]})
    except ValueError:
        return False


def supply_schema(body):
    if not isinstance(body, dict) or body.get("method") != SUPPLIES:
        return None
    try:
        schema = BillingSchema(body["params"]["accountId"], {SUPPLIES: body["classname"]})
        if body == schema.supplies_request():
            return schema
    except (ValueError, KeyError, TypeError):
        pass
    return None


def read_response(response, limit, *, json_required=False):
    try:
        if response.status in (401, 403) or 300 <= response.status < 400:
            raise portal.ReauthenticationRequired()
        if response.status != 200:
            raise RuntimeError("HTTP unavailable")
        mime = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if mime == "text/html":
            raise portal.ReauthenticationRequired()
        if json_required and mime != "application/json":
            raise portal.ParseError("Unexpected response type")
        raw = response.body()
        if len(raw) > limit:
            raise portal.ParseError("Oversized response")
        return raw
    finally:
        response.dispose()


def probe(request, csrf, schema, *, renew=False, report=None):
    """Use only the official browser context's request client, never export its state."""
    if report is None:
        report = {}
    if not isinstance(csrf, str) or not csrf:
        raise portal.ReauthenticationRequired()
    headers = {"CSRF-Token": csrf, "Origin": HOME.rstrip("/"), "Referer": HOME}

    def apex(body, limit):
        response = request.post(portal.ENDPOINT, params=portal.billing_query(),
                                data=body, headers=headers, max_redirects=0,
                                timeout=TIMEOUT)
        return portal._result(read_response(response, limit, json_required=True))

    def timer(extend=False):
        params = {"buster": str(time.time_ns() // 1_000_000)}
        if extend:
            params["updateTimedOutSession"] = "true"
        response = request.get(portal.SESSION_ENDPOINT, params=params,
                               headers={"Cache-Control": "no-cache", "Referer": HOME},
                               max_redirects=0, timeout=TIMEOUT)
        return portal.parse_session_remaining(read_response(response, portal.SESSION_RESPONSE_LIMIT))

    result = apex(portal.login_status_request(), portal.SESSION_RESPONSE_LIMIT)
    if result is False:
        raise portal.ReauthenticationRequired()
    if result is not True:
        raise portal.ParseError("Invalid login status")
    report["autenticato"] = True
    report["secondi_residui"] = timer()
    report["forniture"] = len(schema.supplies(apex(schema.supplies_request(), portal.LIST_LIMIT)))
    if renew:
        # Measure just before the renewal; do not renew an already expired session.
        before = timer()
        after = timer(True)
        confirmed = timer()
        report.update(sr_prima=before, sr_dopo=after, sr_verifica=confirmed)
        report["rinnovo_confermato"] = after > before and confirmed > before
        # A session already at its maximum may not show a measurable increase.
        if not report["rinnovo_confermato"]:
            report["rinnovo"] = "non_dimostrato"
    report["esito"] = "http_verificato_nel_contesto_browser"
    return report


def local_cookie_jar(cookies):
    """Narrow the temporary session to the exact HTTPS portal host and original paths."""
    jar = aiohttp.CookieJar()
    now = time.time()
    for item in cookies:
        if item.get("domain", "").lower() not in ("my.aqp.it", ".my.aqp.it", ".aqp.it"):
            continue
        path = item.get("path", "")
        if not path.startswith("/") or type(item.get("expires")) not in (int, float):
            continue
        expiry = item["expires"]
        if expiry != -1 and expiry <= now:
            continue
        # Narrow any parent-domain cookie to this host, never broaden its scope.
        cookie = SimpleCookie()
        cookie[item["name"]] = item["value"]
        morsel = cookie[item["name"]]
        morsel["path"] = path
        morsel["secure"] = True
        morsel["httponly"] = bool(item.get("httpOnly"))
        if expiry != -1:
            morsel["expires"] = formatdate(expiry, usegmt=True)
        jar.update_cookies(cookie, response_url=URL(HOME))
    return jar


async def verify_invoice(access, schema, selection, report):
    history, document = selection
    contract = normalize_contract(history["params"]["numeroContratto"])
    schema.classes[HISTORY] = history["classname"]
    schema.classes[PDF] = document["classname"]
    request = schema.bills_request(contract, None)
    if any(history.get(key, False) != value for key, value in request.items()):
        raise portal.ParseError("History selection mismatch")
    bills, cursor = schema.page(await access.read(request, portal.LIST_LIMIT))
    if cursor is not None:
        raise portal.ParseError("Unexpected history cursor")
    report["righe"] = len(bills)
    matches = [bill for bill in bills if bill.number == str(document["params"]["fattura"])
               and bill.contract == contract]
    if len(matches) != 1:
        raise portal.ParseError("Invoice selection mismatch")
    bill = matches[0]
    request = schema.document_request(bill)
    if any(document.get(key, False) != value for key, value in request.items()):
        raise portal.ParseError("Document selection mismatch")
    client = portal.MyAQP(access, schema, [contract])
    pdf = await client.download(bill, max_bytes=portal.MAX_PDF)
    await asyncio.to_thread(validate_document, "aqp", bill, pdf)
    report["pdf_verificati"] = 1


async def independent_probe(cookies, csrf, schema, expected, *, renew, report, selection=None, on_ready=None):
    """One local read-only experiment. Stop on rejection; never reauthenticate."""
    jar = local_cookie_jar(cookies)
    if not jar.filter_cookies(URL(portal.ENDPOINT)) or not csrf:
        raise portal.ReauthenticationRequired()
    headers = {"CSRF-Token": csrf, "Origin": HOME.rstrip("/"), "Referer": HOME}
    async with aiohttp.ClientSession(cookie_jar=jar, headers=headers,
                                     timeout=aiohttp.ClientTimeout(total=15),
                                     trust_env=False) as session:
        async def authorized():
            return session

        async with portal.Access(authorized) as access:
            await access.check_authenticated()
            report["autenticato"] = True
            report["secondi_residui"] = await portal._session_remaining(session)
            supplies = schema.supplies(await access.read(schema.supplies_request(), portal.LIST_LIMIT))
            if not expected or schema.records != expected:
                report["esito"] = "forniture_diverse"
                return report
            report.update(forniture=len(supplies), stesse_forniture=True)
            if selection is not None:
                report["fase"] = "storico_pdf"
                await verify_invoice(access, schema, selection, report)
            if renew:
                before = await portal._session_remaining(session)
                after = await portal._session_remaining(session, renew=True)
                confirmed = await portal._session_remaining(session)
                report.update(sr_prima=before, sr_dopo=after, sr_verifica=confirmed,
                              rinnovo_confermato=after > before and confirmed > before)
                if not report["rinnovo_confermato"]:
                    report["rinnovo"] = "non_dimostrato"
            report.update(esito="http_verificato_con_aiohttp", sessione_indipendente=True)
            if on_ready is not None:
                if selection is None:
                    raise ValueError("Validate a bill first")
                await on_ready(access, schema, session, expected, selection)
    return report


def run(chromium, renew, wait_seconds, *, independent=False, pdf=False, save_state=None, on_ready=None):
    from playwright.sync_api import sync_playwright

    report = {"esito": "accesso_non_verificato", "trasporto": "http_contesto_browser",
              "sessione_indipendente": False, "persistenza": "non_testata"}
    pending = None
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False, executable_path=chromium)
        try:
            context = browser.new_context(locale="it-IT", accept_downloads=False)
            page = context.new_page()
            observed = {}

            def observe(req):
                # Inspect only the specific authenticated read; never inspect login bodies.
                if req.method != "POST" or not authenticated_apex(req.url):
                    return
                try:
                    body = req.post_data_json
                    if pdf and isinstance(body, dict) and body.get("method") in (HISTORY, PDF):
                        method = body["method"]
                        if method == HISTORY:
                            observed.pop(PDF, None)
                        if method == HISTORY or HISTORY in observed:
                            # Only the fields used for billing comparisons, never login data.
                            observed[method] = {k: body[k] for k in (
                                "namespace", "classname", "method", "params",
                                "isContinuation", "cacheable") if k in body}
                        return
                    schema = supply_schema(body)
                    if schema is not None:
                        csrf = req.header_value("csrf-token")
                        if csrf:
                            observed.update(schema=schema, csrf=csrf)
                except (ValueError, TypeError, KeyError):
                    return

            page.on("request", observe)
            page.goto(LOGIN, wait_until="domcontentloaded", timeout=45_000)
            print("Accedi nel browser, completa i controlli richiesti e apri le forniture.",
                  flush=True)
            deadline = time.monotonic() + wait_seconds
            while not observed and time.monotonic() < deadline and not page.is_closed():
                page.wait_for_timeout(250)
            if not observed:
                report["esito"] = "forniture_non_osservate"
                return report
            location = urlsplit(page.url)
            if location.scheme != "https" or location.netloc != "my.aqp.it":
                return report
            report["csrf_presente"] = True
            try:
                probe(context.request, observed["csrf"], observed["schema"],
                      renew=renew and not independent, report=report)
                if not independent:
                    return report
                if not observed["schema"].records:
                    report["esito"] = "forniture_non_osservate"
                    return report
                original = dict(observed["schema"].records)
                if pdf:
                    print("Apri lo storico di un contratto e richiedi una sola fattura PDF.",
                          flush=True)
                    deadline = time.monotonic() + wait_seconds
                    while PDF not in observed and time.monotonic() < deadline and not page.is_closed():
                        page.wait_for_timeout(250)
                    if HISTORY not in observed or PDF not in observed:
                        report["esito"] = "fattura_non_osservata"
                        return report
                    probe(context.request, observed["csrf"], observed["schema"],
                          renew=False, report=report)
                    if observed["schema"].records != original:
                        report["esito"] = "forniture_diverse"
                        return report
                pending = (context.cookies([portal.ENDPOINT, portal.SESSION_ENDPOINT]),
                           observed["csrf"], observed["schema"], original)
                expires_at = time.time() + min(report["secondi_residui"], store.MAX_AGE)
            except portal.ReauthenticationRequired:
                report["esito"] = "accesso_richiesto"
            except (ValueError, KeyError, TypeError):
                report["esito"] = "risposta_non_valida"
            except RuntimeError:
                report["esito"] = "servizio_non_disponibile"
            if pending is None:
                return report
        finally:
            browser.close()

    # No browser or Playwright context exists past this point.
    selection = (observed[HISTORY], observed[PDF]) if pdf else None
    if save_state is not None:
        cookies, csrf, schema, expected = pending
        phrase = getpass.getpass("Passphrase locale di almeno 12 caratteri (non quella MyAQP): ")
        if phrase != getpass.getpass("Ripeti la passphrase locale: "):
            raise ValueError("Passphrase mismatch")
        if expires_at <= time.time():
            raise ValueError("State expired")
        state = dict(cookies=cookies, csrf=csrf, accounts=schema.accounts,
                     classes=schema.classes, expected=expected, selection=selection,
                     expires=expires_at)
        store.save(save_state, state, phrase)
        return {"esito": "stato_cifrato_pronto", "browser_chiuso": True,
                "persistenza": "in_attesa_verifica", "sessione_indipendente": False}
    report = {"esito": "accesso_non_verificato", "trasporto": "aiohttp",
              "browser_chiuso": True, "sessione_indipendente": False,
              "persistenza": "non_testata", "csrf_presente": True}
    try:
        return asyncio.run(independent_probe(*pending, renew=renew, report=report,
                                             selection=selection, on_ready=on_ready))
    except portal.ReauthenticationRequired:
        report["esito"] = "accesso_richiesto"
    except (ValueError, KeyError, TypeError):
        report["esito"] = "risposta_non_valida"
    except (RuntimeError, aiohttp.ClientError, OSError, TimeoutError):
        report["esito"] = "servizio_non_disponibile"
    return report


def resume(path, renew, *, on_ready=None):
    state = store.consume(path, getpass.getpass("Passphrase locale: "))
    schema = BillingSchema(state["accounts"], state["classes"])
    expected = {key: tuple(value) for key, value in state["expected"].items()}
    report = {"esito": "accesso_non_verificato", "trasporto": "aiohttp",
              "browser_chiuso": True, "sessione_indipendente": False,
              "persistenza": "non_verificata", "csrf_presente": True}
    try:
        asyncio.run(independent_probe(state["cookies"], state["csrf"], schema, expected,
                                      renew=renew, report=report, selection=state["selection"], on_ready=on_ready))
        if report["sessione_indipendente"]:
            report["persistenza"] = "verificata_tra_processi"
    except portal.ReauthenticationRequired:
        report["esito"] = "accesso_richiesto"
    except (ValueError, KeyError, TypeError):
        report["esito"] = "risposta_non_valida"
    except (RuntimeError, aiohttp.ClientError, OSError, TimeoutError):
        report["esito"] = "servizio_non_disponibile"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="Percorso del Chromium/Chrome locale")
    parser.add_argument("--renew", action="store_true", help="Verifica anche un rinnovo")
    parser.add_argument("--independent", action="store_true",
                        help="Esperimento locale aiohttp dopo la chiusura del browser; "
                             "usa solo se consentito dal portale")
    parser.add_argument("--pdf", action="store_true", help="Verifica anche una fattura")
    state_group = parser.add_mutually_exclusive_group()
    state_group.add_argument("--save-state", help="File cifrato locale monouso, fuori dal repository")
    state_group.add_argument("--resume-state", help="Consuma il file cifrato senza browser")
    parser.add_argument("--wait", type=int, default=180, help="Secondi per l'accesso manuale")
    args = parser.parse_args()
    if not 30 <= args.wait <= 600:
        parser.error("--wait deve essere tra 30 e 600 secondi")
    if (args.pdf or args.save_state) and not args.independent:
        parser.error("--pdf e --save-state richiedono --independent")
    if args.resume_state and (args.chromium or args.independent or args.pdf):
        parser.error("--resume-state si usa senza opzioni browser o --pdf")
    if args.save_state and args.renew:
        parser.error("Usa --renew nella seconda esecuzione")
    logging.disable(logging.CRITICAL)
    try:
        report = (resume(args.resume_state, args.renew) if args.resume_state else
                  run(args.chromium, args.renew, args.wait, independent=args.independent,
                      pdf=args.pdf, save_state=args.save_state))
    except ImportError:
        parser.exit(1, "Installa le dipendenze locali (Playwright e cryptography per le rispettive opzioni).\n")
    except Exception:
        # Browser errors can contain private URLs, headers or session information.
        report = {"esito": "diagnostica_interrotta", "sessione_indipendente": False}
    print(json.dumps(report, indent=2), flush=True)
    expected = ("stato_cifrato_pronto" if args.save_state else
                "http_verificato_con_aiohttp" if args.independent or args.resume_state
                else "http_verificato_nel_contesto_browser")
    return int(report["esito"] != expected
               or (args.renew and not report.get("rinnovo_confermato")))


if __name__ == "__main__":
    raise SystemExit(main())
