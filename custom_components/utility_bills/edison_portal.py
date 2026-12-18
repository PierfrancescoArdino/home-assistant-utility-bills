"""Edison account, contract selection and bounded history import."""
import asyncio
import base64
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
import json
import re
from urllib.parse import urlencode

import aiohttp
from pypdf import PdfReader

from .edison import ROOT, LISTS
from .parsers import extract_contract, _record
from .portals import DocumentUnavailable, ReauthenticationRequired, RemoteBill
from .supplies import validate_supply

PORTAL_TOKEN_URL = "https://www.edisonenergia.it/ping/as/token"
ISSUER = "https://auth.pingone.eu/441ba2d3-a435-4716-8b3c-f3c26a63ba2e/as"


def client_id_hint(token):
    """Treat the JWT claim as a form hint only. Edison validates the grant."""
    if not isinstance(token, str) or len(token) > 16384:
        return ""
    try:
        _, payload, _ = token.split(".")
        raw = base64.b64decode(payload + "=" * (-len(payload) % 4), altchars=b"-_", validate=True)
        claims = json.loads(raw)
    except (ValueError, RecursionError):
        return ""
    if not isinstance(claims, dict) or claims.get("iss") != ISSUER:
        return ""
    value = claims.get("client_id")
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9._~-]{1,128}", value) else ""


def sync_failure(client, exc):
    """Return bounded codes, never server text, identifiers or request URLs."""
    if isinstance(exc, DocumentUnavailable):
        return f"pdf_http_{exc.status}"
    stage = getattr(client, "stage", None)
    if stage not in ("supplies", "renew", "selection", "history", "rows", "pdf", "import"):
        stage = "sync"
    if isinstance(exc, (TimeoutError, aiohttp.ClientError, OSError)):
        code = "network"
    elif isinstance(exc, KeyError):
        key = exc.args[0] if exc.args else None
        code = ("missing_" + key if key in ("bollette", "numtotalebollette", "numerobolletta",
                                             "contratti", "codicecontratto") else "missing_field")
    elif isinstance(exc, ValueError) and str(exc) in (
            "wrong history", "incomplete page", "contract mismatch", "point mismatch",
            "ambiguous bill", "changed supply", "bad PDF", "ambiguous response",
            "provider unavailable", "unexpected response", "oversized"):
        code = str(exc).lower().replace(" ", "_")
    elif isinstance(exc, (ValueError, TypeError, AttributeError)):
        code = "invalid_data"
    else:
        code = "failed"
    return stage + "_" + code


def fields(data):
    out = {}
    for key, value in data.items():
        name = re.sub(r"[-_ ]", "", key.lower())
        if name in out and out[name] != value:
            raise ValueError("ambiguous response")
        out[name] = value.strip() if isinstance(value, str) else value
    return out


def contracts(payload):
    result = {}
    for raw in payload["contratti"]:
        row = fields(raw)
        code = row["codicecontratto"]
        pod, pdr = row.get("pod"), row.get("pdr")
        if not isinstance(code, str) or not re.fullmatch("[0-9]{1,32}", code) or bool(pod) == bool(pdr):
            continue
        utility = "electricity" if pod else "gas"
        name = "Edison " + ("Luce" if pod else "Gas") + " · " + (pod or pdr)
        try:
            supply = validate_supply(dict(name=name, active=True, percent="0", provider="edison",
                                          utility=utility, contract_id=pod or pdr))
        except ValueError:
            continue
        item = dict(code=code, point=supply["contract_id"], utility=utility,
                    label=name + " · " + code + " · " + (row.get("stato") or "?"))
        if code in result and result[code] != item:
            raise ValueError("conflicting contract")
        result[code] = item
    if not result:
        raise ValueError("no recognized supply")
    return result


class EdisonAuthError(ReauthenticationRequired):
    """Only fixed reason codes may cross into the ledger."""

    def __init__(self, reason):
        super().__init__()
        self.reason = reason


async def request(url, token=None, *, form=None, pdf=False):
    headers = {"Accept": "application/json"}
    if token is not None:
        if not isinstance(token, str) or len(token) > 16384 or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token):
            raise ReauthenticationRequired
        headers["Authorization"] = "Bearer " + token
    if pdf:
        headers["Content-Type"] = "application/json"
    async with asyncio.timeout(25), aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as session:
        async with session.request("POST" if pdf or form else "GET", url, headers=headers,
                                   data=b"" if pdf else form, allow_redirects=False) as response:
            if response.status in (401, 403) or (form and response.status == 400):
                stage = "refresh" if form else "pdf" if pdf else "api"
                raise EdisonAuthError(f"{stage}_{response.status}")
            if response.status != 200:
                if pdf:
                    raise DocumentUnavailable(response.status)
                raise ValueError("provider unavailable")
            raw = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                raw.extend(chunk)
                if len(raw) > (24_000_000 if pdf else 4_000_000):
                    raise ValueError("oversized")
            data = json.loads(raw)
            if pdf:
                return data
            if not isinstance(data, dict) or data.get("_header", {}).get("stato", 0) != 0:
                raise ValueError("unexpected response")
            return data if not token else fields(data)


async def discover_supplies(token):
    return contracts(await request(ROOT + LISTS[0][1], token))


async def renew(secret, save):
    """Renew the chosen Edison grant once and persist the next token."""
    client_id = secret.get("client_id", "")
    refresh_token = secret.get("refresh_token", "")
    if (not re.fullmatch(r"[A-Za-z0-9._~-]{1,128}", client_id)
            or not refresh_token or len(refresh_token) > 16384
            or any(c.isspace() for c in refresh_token)):
        raise EdisonAuthError("refresh_unavailable")
    if secret.get("portal_renewal") is True:
        endpoint = PORTAL_TOKEN_URL
    else:
        metadata = await request(ISSUER + "/.well-known/openid-configuration")
        endpoint = ISSUER + "/token"
        if metadata.get("issuer") != ISSUER or metadata.get("token_endpoint") != endpoint:
            raise ValueError("issuer mismatch")
    await save({})  # A lost response must not trigger replay after a restart.
    reason = "refresh_unconfirmed"
    try:
        try:
            data = await request(endpoint, form={
                "grant_type": "refresh_token", "client_id": client_id,
                "refresh_token": refresh_token})
        except aiohttp.ClientConnectorError:
            # Failed to connect, before any HTTP request could reach this endpoint.
            # Do not restore on read timeout, disconnect or an ambiguous response.
            await save(secret)
            raise
        reason = "refresh_invalid_response"
        token = data["access_token"]
        lifetime = data["expires_in"]
        next_refresh = data.get("refresh_token", refresh_token)
        if (data.get("token_type", "").lower() != "bearer"
                or not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token)
                or len(token) > 16384 or type(lifetime) is not int or not 0 < lifetime <= 31_536_000
                or not isinstance(next_refresh, str) or not 0 < len(next_refresh) <= 16384
                or any(c.isspace() for c in next_refresh)
                or (secret.get("portal_renewal") and next_refresh == refresh_token)):
            raise ReauthenticationRequired
        now = datetime.now(timezone.utc)
        updated = dict(secret, token=token, refresh_token=next_refresh,
                       expires_at=now.timestamp() + lifetime, last_renewal=now.isoformat())
        reason = "refresh_storage_failed"
        await save(updated)
        return updated
    except aiohttp.ClientConnectorError:
        raise RuntimeError("Edison connection unavailable") from None
    except EdisonAuthError:
        raise
    except Exception:
        raise EdisonAuthError(reason) from None


def day(raw):
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y%m%d", "%d%m%Y"):
        try:
            parsed = datetime.strptime(raw, fmt)
            if parsed.strftime(fmt) == raw and 1900 <= parsed.year <= 2100:
                return parsed.date().isoformat()
        except (ValueError, TypeError):
            pass
    raise ValueError("date")


def verified_record(bill, pdf, row):
    point = extract_contract("edison", bill.utility, pdf)
    pages = PdfReader(BytesIO(pdf)).pages
    text = " ".join(page.extract_text() or "" for page in pages[:3])
    if (point != bill.contract or "edison" not in text.lower()
            or not re.search(r"(?<!\d)0*" + re.escape(bill.number) + r"(?!\d)", text)):
        raise ValueError("document mismatch")
    amount = row["importototale"]
    if not re.fullmatch(r"-?\d+(?:[.,]\d{1,2})?", amount):
        raise ValueError("amount")
    value = int(Decimal(amount.replace(",", ".")) * 100)
    printed = {int(Decimal(v.replace(".", "").replace(",", ".")) * 100)
               for v in re.findall(r"(?<![\d.])-?\d+(?:\.\d{3})*,\d{2}(?!\d)", text)}
    if value not in printed:
        raise ValueError("amount mismatch")
    return _record("edison", bill.utility, bill.number, day(row["dataemissione"]),
                   day(row["datascadenza"]), day(row["periodocompetenzainizio"]),
                   day(row["periodocompetenzafine"]), value, contract_id=point)


class Edison:
    provider = "edison"

    def __init__(self, secret, selected, start, save):
        self.secret, self.selected, self.start, self.save = secret, selected, start, save
        self.rows = {}
        self.renewed = False

    async def bills(self):
        self.stage = "supplies"
        expires_at = self.secret.get("expires_at")
        try:
            if expires_at and expires_at <= datetime.now(timezone.utc).timestamp():
                raise ReauthenticationRequired
            available = await discover_supplies(self.secret["token"])
        except ReauthenticationRequired:
            self.stage = "renew"
            self.renewed = True
            self.secret = await renew(self.secret, self.save)
            self.stage = "supplies"
            available = await discover_supplies(self.secret["token"])
        for item in self.selected:
            self.stage = "selection"
            code = item["code"]
            if any(available[code][k] != item[k] for k in ("point", "utility")):
                raise ValueError("changed supply")
            end = date.today()
            start = date.fromisoformat(self.start)
            while end >= start:
                first = max(start, end - timedelta(days=364))
                async for bill in self.window(item, first, end):
                    yield bill
                end = first - timedelta(days=1)

    async def window(self, item, first, end):
        code = item["code"]
        known = set()
        for index in range(50):
            query = urlencode(dict(inizioPeriodo=first, finePeriodo=end, numElemPagina=12, numPagina=index))
            self.stage = "history"
            page = await request(ROOT + "verifiche/v1/recuperoListaBollette/" + code + "?" + query,
                                 self.secret["token"])
            self.stage = "rows"
            if page.get("codicecontratto") and page["codicecontratto"] != code:
                raise ValueError("wrong history")
            if any(page.get(k) and page[k].upper() != item["point"] for k in ("pod", "pdr")):
                raise ValueError("wrong history")
            rows, total = page["bollette"], int(page["numtotalebollette"])
            if not 0 <= total <= 600 or len(rows) != min(12, total - index * 12):
                raise ValueError("incomplete page")
            for raw in rows:
                self.stage = "rows"
                row = fields(raw)
                for key in ("codicecontratto", "codicecontrattocommodity"):
                    if row.get(key) and row[key] != code:
                        raise ValueError("contract mismatch")
                for key in ("pod", "pdr"):
                    if row.get(key) and row[key].upper() != item["point"]:
                        raise ValueError("point mismatch")
                number = row["numerobolletta"].lstrip("0")
                if not re.fullmatch("[0-9]{1,32}", number) or number in known:
                    raise ValueError("ambiguous bill")
                known.add(number)
                bill = RemoteBill(item["point"], item["utility"], number, code + "/" + number)
                self.rows[bill.document_id] = row
                yield bill
                self.rows.pop(bill.document_id, None)
            if len(known) == total:
                return

    async def download(self, bill, *, max_bytes):
        self.stage = "pdf"
        code, number = bill.document_id.split("/")
        url = ROOT + "downloads/v1/bolletta/" + number + "?" + urlencode(
            dict(flagSintesiDettaglio="S", tipologia="COMMODITY", codiceContratto=code))
        encoded = await request(url, self.secret["token"], pdf=True)
        pdf = base64.b64decode(encoded, validate=True)
        if len(pdf) > max_bytes or not pdf.startswith(b"%PDF-") or not pdf.rstrip().endswith(b"%%EOF"):
            raise ValueError("bad PDF")
        self.stage = "import"
        return pdf

    def validate(self, bill, pdf):
        try:
            return verified_record(bill, pdf, self.rows[bill.document_id])
        except Exception:
            raise ValueError("review required") from None
