#!/usr/bin/env python3
"""Diagnostic for a caller-authorized WINDTRE account, through HTTP only."""

import argparse
from getpass import GetPassWarning, getpass
from http.cookiejar import CookieJar
import json
import re
import sys
import warnings
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import (
    HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener,
)

GATEWAY = "https://apigw.windtre.it/api/v2/customer/partner/store/W3_ENERGY_BILLS"
ENERGY = "my.windtrelucegas.it"
SSO_PATH = "/ac/bollette.sso"
BILL_PATHS = {
    "/ac/bollette",
    "/ac/bollette.html",
    "/content/windtre-lucegas/it/it/ac/bollette.html",
}
MAX_JSON = 256 * 1024
REDIRECTS = {301, 302, 303, 307, 308}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_once(opener, request):
    try:
        return opener.open(request, timeout=15)
    except HTTPError as error:
        return error  # Status and headers remain available without following redirects.


def allowed_energy_url(url, paths):
    if not isinstance(url, str) or len(url) > 8192 or any(ord(char) < 33 for char in url):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and parts.netloc == ENERGY and parts.path in paths and not parts.fragment


def classify_gateway_redirect(location, *, show_host=False):
    """Return fixed labels and optionally display a hostname locally on stderr."""
    if not location:
        return "location_missing"
    if len(location) > 8192 or any(ord(char) < 33 for char in location):
        return "invalid_location"
    try:
        target = urljoin(GATEWAY, location)
        parts = urlsplit(target)
    except ValueError:
        return "invalid_location"
    if parts.scheme != "https":
        return "non_https_destination"
    if not parts.netloc:
        return "invalid_location"
    if allowed_energy_url(target, {SSO_PATH}):
        return "energy_sso"
    if parts.netloc == ENERGY:
        return "energy_other"
    if parts.netloc in {"ac.windtre.it", "oa.windtre.it"}:
        if "/login" in parts.path.lower():
            return "windtre_login"
        return "windtre_account"
    if parts.netloc == "apigw.windtre.it":
        return "windtre_gateway"
    if parts.netloc == "validate.perfdrive.com":
        return "radware_bot_validation"
    if show_host and parts.hostname and not (parts.username or parts.password):
        host = parts.hostname
        if len(host) <= 253 and re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", host):
            print("Dominio del redirect (solo locale): " + host, file=sys.stderr)
    return "other_destination"


def start_session(gateway, access_token, account_id, contract_id, energy_account_id, *, show_host=False):
    body = json.dumps({"contractId": contract_id, "customerId": energy_account_id},
                      separators=(",", ":")).encode("utf-8")
    request = Request(GATEWAY, data=body, method="POST", headers={
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": "Bearer " + access_token,
        "Customer-Id": account_id,
    })
    with request_once(gateway, request) as response:
        result = {"gateway_http": response.code}
        if response.code in REDIRECTS:
            result["gateway_redirect"] = classify_gateway_redirect(
                response.headers.get("Location"), show_host=show_host)
        if response.code != 200:
            return result, None
        raw = response.read(MAX_JSON + 1)
        if len(raw) > MAX_JSON:
            return dict(result, error="gateway_response_too_large"), None
        try:
            envelope = json.loads(raw)
        except (UnicodeError, ValueError):
            return dict(result, error="gateway_response_not_json"), None
        data = envelope.get("data") if isinstance(envelope, dict) else None
        url = data.get("redirectUrl") if isinstance(data, dict) else None
        if not url:
            return dict(result, error="redirect_url_missing"), None
        if not allowed_energy_url(url, {SSO_PATH}):
            return dict(result, error="unexpected_sso_destination"), None
        return dict(result, redirect_url_validated=True), url


def follow_energy(opener, url):
    statuses = []
    for _ in range(5):
        with request_once(opener, Request(url, method="GET")) as response:
            statuses.append(response.code)
            if response.code == 200 and urlsplit(url).path == "/ac/bollette":
                return {"energy_http": statuses, "reached_bills_page": True}
            if response.code not in REDIRECTS:
                return {"energy_http": statuses, "error": "energy_unexpected_response"}
            location = response.headers.get("Location")
        if not location or any(ord(char) < 33 for char in location):
            return {"energy_http": statuses, "error": "energy_redirect_missing"}
        try:
            target = urljoin(url, location)
        except ValueError:
            target = None
        if not allowed_energy_url(target, BILL_PATHS):
            return {"energy_http": statuses, "error": "unexpected_energy_redirect"}
        url = target
    return {"energy_http": statuses, "error": "energy_redirect_limit"}


def probe(access_token, account_id, contract_id, energy_account_id, *, show_host=False):
    if (len(access_token) > 16384 or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", access_token)
            or not all(re.fullmatch(r"[0-9]{1,32}", value)
                       for value in (account_id, contract_id, energy_account_id))):
        return {"state": "error", "error": "invalid_input"}
    details = {}
    try:
        details, sso = start_session(build_opener(NoRedirect()), access_token,
                                     account_id, contract_id, energy_account_id, show_host=show_host)
        if not sso:
            return {"state": "stopped", **details}
        cookies = CookieJar()
        energy = build_opener(NoRedirect(), HTTPCookieProcessor(cookies))
        details.update(follow_energy(energy, sso))
        token_cookie = any(cookie.name == "mToken" and not cookie.is_expired() for cookie in cookies)
        details["energy_session_cookie"] = token_cookie
        details["state"] = "ok" if token_cookie and details.get("reached_bills_page") else "partial"
        return details
    except (OSError, URLError, ValueError):
        return {"state": "stopped", **details, "error": "http_transport_failed"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show-redirect-host", action="store_true",
                        help="Mostra solo il dominio inatteso sul terminale, fuori dal JSON")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        print('{"state":"stopped","error":"interactive_terminal_required"}')
        return 1
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            access_token = getpass("Access token autorizzato per il tuo account WINDTRE: ").strip()
            account_id = getpass("Customer-Id dell’Area Clienti: ").strip()
            contract_id = getpass("contractId del tuo contratto WINDTRE: ").strip()
            energy_account_id = getpass("customerId della tua fornitura Energia: ").strip()
        result = probe(access_token, account_id, contract_id, energy_account_id,
                       show_host=args.show_redirect_host)
    except (GetPassWarning, EOFError, KeyboardInterrupt):
        result = {"state": "interrupted"}
    print(json.dumps(result, indent=2))
    return 0 if result["state"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
