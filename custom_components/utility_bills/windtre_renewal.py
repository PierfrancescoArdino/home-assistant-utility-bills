"""Optional renewal for the single, explicitly linked WINDTRE energy account."""
from datetime import datetime, timezone
import json
import re
from urllib.parse import parse_qs, urljoin, urlsplit

import aiohttp

from . import windtre_session as oauth
from .windtre_portal import billing, discover, session_value

ACCOUNT = "https://apigw.windtre.it/api/v1/ch/auth/capabilities/account"
BILLS = "https://apigw.windtre.it/api/v2/customer/partner/store/W3_ENERGY_BILLS"
DESTINATION = "/content/windtre-lucegas/it/it/ac/bollette.html?source=web"
ORIGIN = "https://my.windtrelucegas.it"


def account_link(data):
    """Only a single unambiguous relationship. No external account ID inputs."""
    try:
        if "ENERGY_W3" not in data["capabilities"]:
            raise ValueError
        contract, = data["telcoAsset"]["contracts"]
        customer = contract["customerId"]
        if not any(row["id"] == customer for row in data["customers"]):
            raise ValueError
        energy, = {item["customerId"] for item in data["energyAssetW3"]}
        if data.get("energyW3Asset", {}).get("customerId", energy) != energy:
            raise ValueError
        if not all(isinstance(v, str) and re.fullmatch(r"[0-9]{1,32}", v)
                   for v in (customer, energy, contract["id"])):
            raise ValueError
        return customer, {"contractId": contract["id"], "customerId": energy}
    except (AttributeError, TypeError, KeyError, ValueError):
        raise oauth.AuthorizationRequired("account_mismatch") from None


def checked_link(data):
    try:
        link = data["redirectUrl"]
        if not oauth.valid(link) or "#" in link or not oauth.valid(data["token"]):
            raise ValueError
        url = urlsplit(link)
        if (url.scheme != "https" or url.netloc != "my.windtrelucegas.it"
                or url.path != "/ac/bollette.sso"
                or not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", data["id"])):
            raise ValueError
        fields = parse_qs(url.query, strict_parsing=True, keep_blank_values=True, max_num_fields=3)
        if fields != {"token": [data["token"]], "uuid": [data["id"]], "source": ["web"]}:
            raise ValueError
        return link
    except (KeyError, ValueError, TypeError):
        raise oauth.AuthorizationRequired("invalid_handoff") from None


def redirect_category(location, origin):
    """Classify without recording or requesting any server-supplied URL."""
    if not location:
        return "missing"
    if (not isinstance(location, str) or not location.strip() or "\\" in location
            or any(ord(c) < 32 or ord(c) == 127 for c in location)):
        return "invalid"
    try:
        target = urlsplit(urljoin(origin, location.strip()))
        if target.scheme != "https":
            return "non_https"
        if target.username is not None or not target.hostname or target.port not in (443, None):
            return "invalid"
    except ValueError:
        return "invalid"
    host = target.hostname
    if host not in {"apigw.windtre.it", "ac.windtre.it", "www.windtre.it", "windtre.it",
                    "oa.windtre.it", "my.windtrelucegas.it"}:
        return "other_host"
    path = target.path.lower().rstrip("/")
    if host == "apigw.windtre.it" and path == urlsplit(origin).path.lower():
        return "same_path"
    if host == "oa.windtre.it" or re.search(r"/(login|signin|authorize|oauth2|sso|sessione-scaduta)(/|$)", path):
        return "sign_in"
    if host == "apigw.windtre.it":
        return "gateway"
    if host == "my.windtrelucegas.it":
        return "energy"
    return "customer_area" if host == "ac.windtre.it" else "website"


def redirect_summary(location, origin):
    """Keep only a short DNS suffix and fixed purpose, never the subdomain or URL."""
    category = redirect_category(location, origin)
    info = {"redirect": category}
    if category != "other_host":
        return info
    target = urlsplit(urljoin(origin, location.strip()))
    host = target.hostname.rstrip(".")
    if len(host) > 253 or not all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in host.split(".")
    ):
        return info
    suffix = ".".join(host.split(".")[-2:])
    if re.fullmatch(r"[a-z][a-z0-9-]{0,22}\.[a-z]{2,12}", suffix) and not suffix.startswith("xn--"):
        info["dns_suffix"] = suffix
    path = target.path.lower()
    if re.search(r"/(login|signin|authorize|oauth2|sso|sessione-scaduta)([./]|$)", path):
        info["purpose"] = "sign_in"
    elif re.search(r"/(captcha|challenge|blocked|denied|block)([./]|$)", path):
        info["purpose"] = "challenge"
    return info


def _check_redirect(response, origin, entry):
    """Recognize a protection redirect without following it or logging the URL."""
    if response.status not in (301, 302, 303, 307, 308):
        return
    entry.update(redirect_summary(response.headers.get("Location"), origin))
    if entry.get("dns_suffix") == "perfdrive.com":
        raise oauth.ServiceUnavailable("portal_protected")


async def gateway(client, access, account=None, *, diagnostics=None):
    headers = dict(oauth.HEADERS, Authorization="Bearer " + access)
    if account is None:
        request = client.get(ACCOUNT, headers=headers, allow_redirects=False)
    else:
        customer, payload = account_link(account)
        headers["Customer-Id"] = customer
        request = client.post(BILLS, json=payload, headers=headers, allow_redirects=False)
    # Never expose request headers or the complete redirect destination.
    entry = {"stage": "account" if account is None else "W3_ENERGY_BILLS", "result": "transport"}
    if diagnostics is not None:
        diagnostics.append(entry)
    async with request as response:
        entry.update(http=response.status, result="http_error")
        _check_redirect(response, ACCOUNT if account is None else BILLS, entry)
        if response.status in (401, 403):
            raise oauth.AuthorizationRequired("account_denied" if account is None else "handoff_denied")
        if response.status == 429:
            raise billing.BillingError("rate_limited")
        if response.status != 200:
            raise oauth.ServiceUnavailable("gateway_failed")
        entry["result"] = "incomplete"
        raw = bytearray()
        async for part in response.content.iter_chunked(65536):
            if len(raw) + len(part) > 2_000_000:
                entry["result"] = "too_large"
                raise oauth.ServiceUnavailable("response_too_large")
            raw.extend(part)
        try:
            body = json.loads(raw)
        except (ValueError, RecursionError):
            entry["result"] = "invalid_json"
            raise oauth.ServiceUnavailable("gateway_failed") from None
        if not isinstance(body, dict) or "status" not in body:
            entry["result"] = "unexpected_format"
        elif body.get("errorCodes"):
            entry["result"] = "error_codes"
        elif body["status"] != "OK":
            entry["result"] = "status_not_ok"
        elif not isinstance(body.get("data"), dict):
            entry["result"] = "missing_data"
        else:
            entry["result"] = "ok"
        if entry["result"] != "ok":
            raise oauth.ServiceUnavailable("gateway_failed")
        return body["data"]


async def energy_session(access, *, diagnostics=None):
    async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar(),
                                     timeout=aiohttp.ClientTimeout(total=20)) as client:
        account = await gateway(client, access, diagnostics=diagnostics)
        link = checked_link(await gateway(client, access, account, diagnostics=diagnostics))
        # Neither the gateway Bearer nor the billing Basic header belongs on this request.
        async with client.get(link, allow_redirects=False) as response:
            if response.status == 429:
                raise billing.BillingError("rate_limited")
            if response.status >= 500:
                raise oauth.ServiceUnavailable("energy_unavailable")
            if (response.status not in (302, 303, 307)
                    or response.headers.get("Location") not in (DESTINATION, ORIGIN + DESTINATION)):
                entry = {"stage": "energy_sso", "result": "http_error", "http": response.status}
                if diagnostics is not None:
                    diagnostics.append(entry)
                _check_redirect(response, ORIGIN + "/ac/bollette.sso", entry)
                raise oauth.AuthorizationRequired("unexpected_redirect")
            cookie = response.cookies.get("mToken")
            if not cookie or not cookie["secure"] or cookie["path"] != "/":
                raise oauth.AuthorizationRequired("session_missing")
            return session_value(cookie.value)


async def renew(store, secret, *, diagnostics=None):
    """Caller owns sync_lock. Persist rotation before any further network request."""
    async def load():
        return secret.get("oauth")

    async def save(grant):
        await store.async_save(dict(secret, oauth=grant))
        secret["oauth"] = grant

    access, source = await oauth.Session(load, save).access_with_source()
    if diagnostics is not None:
        diagnostics.append({"stage": "oauth", "result": source})
    token = await energy_session(access, diagnostics=diagnostics)
    try:
        available = await discover(token, secret["authorization"])
    except billing.BillingError as exc:
        if str(exc) in ("session", "expired", "http_401", "http_403"):
            raise oauth.AuthorizationRequired("energy_denied") from None
        raise
    if not secret["points"] or not all(tuple(point) in available for point in secret["points"]):
        raise oauth.AuthorizationRequired("selection_changed")
    now = datetime.now(timezone.utc).isoformat()
    updated = dict(secret, token=token, last_renewal=now)
    await store.async_save(updated)
    return updated
