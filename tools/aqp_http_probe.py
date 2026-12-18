"""Local MyAQP diagnostic with manual sign-in and read-only HTTP.

Optional independent-client experiment is limited to the owner's newly authorized
session, in memory, on the same origin. No HAR, disk state, or automatic login.
Only counts, booleans and fixed diagnostic codes are printed.
"""
import argparse
import asyncio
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
from _aqp_local.aqp_schema import BillingSchema, SUPPLIES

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


async def independent_probe(cookies, csrf, schema, expected, *, renew, report):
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
            if renew:
                before = await portal._session_remaining(session)
                after = await portal._session_remaining(session, renew=True)
                confirmed = await portal._session_remaining(session)
                report.update(sr_prima=before, sr_dopo=after, sr_verifica=confirmed,
                              rinnovo_confermato=after > before and confirmed > before)
                if not report["rinnovo_confermato"]:
                    report["rinnovo"] = "non_dimostrato"
            report.update(esito="http_verificato_con_aiohttp", sessione_indipendente=True)
    return report


def run(chromium, renew, wait_seconds, *, independent=False):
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
                # Only this new interactive session; no disk or network log export.
                pending = (context.cookies([portal.ENDPOINT, portal.SESSION_ENDPOINT]),
                           observed["csrf"], observed["schema"],
                           dict(observed["schema"].records))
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
    report = {"esito": "accesso_non_verificato", "trasporto": "aiohttp",
              "browser_chiuso": True, "sessione_indipendente": False,
              "persistenza": "non_testata", "csrf_presente": True}
    try:
        return asyncio.run(independent_probe(*pending, renew=renew, report=report))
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
    parser.add_argument("--wait", type=int, default=180, help="Secondi per l'accesso manuale")
    args = parser.parse_args()
    if not 30 <= args.wait <= 600:
        parser.error("--wait deve essere tra 30 e 600 secondi")
    logging.disable(logging.CRITICAL)
    try:
        report = run(args.chromium, args.renew, args.wait, independent=args.independent)
    except ImportError:
        parser.exit(1, "Installa Playwright nell'ambiente locale.\n")
    except Exception:
        # Browser errors can contain private URLs, headers or session information.
        report = {"esito": "diagnostica_interrotta", "sessione_indipendente": False}
    print(json.dumps(report, indent=2), flush=True)
    expected = ("http_verificato_con_aiohttp" if args.independent
                else "http_verificato_nel_contesto_browser")
    return int(report["esito"] != expected
               or (args.renew and not report.get("rinnovo_confermato")))


if __name__ == "__main__":
    raise SystemExit(main())
