"""Read-only WINDTRE Luce e Gas client. The energy session is separate from telecom OAuth."""
import asyncio
import base64
import json
from contextlib import asynccontextmanager


from . import portals, windtre_billing as billing
from .registry import all_rows, get_seen
from .supplies import find_supply, normalize_contract

SID = "windtre_native"
ORIGIN = "https://my.windtrelucegas.it"


def session_value(value):
    """Allow just the session value, its JSON string or the single-field body."""
    value = value.strip()
    if value.startswith(('"', '{')):
        try:
            value = json.loads(value)
        except ValueError:
            raise billing.BillingError("format") from None
        if isinstance(value, dict) and set(value) == {"mToken"}:
            value = value["mToken"]
    if (not isinstance(value, str) or not value or len(value) > 32768
            or not value.isascii() or not value.isprintable()
            or any(c in value for c in ' "{}<>') or value.startswith("eyJ") and value.count(".") == 2):
        raise billing.BillingError("format")
    return value


def client_authorization(value):
    """Only accept a single Basic credential, never arbitrary headers."""
    if not isinstance(value, str) or len(value) > 4096 or "\r" in value or "\n" in value:
        raise billing.BillingError("client_format")
    value = value.strip()
    if value.lower().startswith("authorization:"):
        value = value.partition(":")[2].strip()
    scheme, _, encoded = value.partition(" ")
    if scheme.lower() == "basic":
        try:
            raw = base64.b64decode(encoded, validate=True)
        except ValueError:
            pass
        else:
            user, _, password = raw.partition(b":")
            if user and password and not any(b < 32 or b == 127 for b in raw):
                return "Basic " + encoded
    raise billing.BillingError("client_format")


async def discover(token, authorization):
    async with transport(token, authorization) as (post, _):
        status, data = await post(billing.BASE + "/customer/contract", None)
    if status in (401, 403):
        raise billing.BillingError("http_" + str(status))
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict) and str(error.get("status")) in ("401", "403"):
        reason = str(error.get("description", "")).lower()
        if "expir" in reason or "scadut" in reason:
            raise billing.BillingError("expired")
        raise billing.BillingError("session")
    body = billing.unpack(status, data)
    return [(kind, point) for kind, point, _ in billing.supplies(body)]


def link_points(db, pairs, mappings):
    """Reuse exact active matches, create only explicitly mapped new supplies."""
    from .supplies import save_supply
    if not pairs or len(set(pairs)) != len(pairs):
        raise ValueError("Invalid selection")
    selected = []
    for kind, point in pairs:
        values = dict(provider="windtre", utility=kind, contract_id=point, active=True)
        sid = find_supply(db["supplies"], values)
        if not sid:
            if (kind, point) not in mappings:
                raise ValueError("Supply changed")
            name = "WINDTRE " + ("Luce" if kind == "electricity" else "Gas") + " · " + point[-4:]
            sid = save_supply(db, dict(values, name=name, **mappings[kind, point]))
        selected.append(sid)
    return selected


def local_points(db):
    return {sid: (item["utility"], normalize_contract(item["contract_id"]))
            for sid, item in db["supplies"].items()
            if item.get("provider") == "windtre" and item["utility"] in ("electricity", "gas")
            and item.get("contract_id") and find_supply(db["supplies"], item) == sid}


def existing(db):
    return {(r["utility"], normalize_contract(r.get("contract_id")), r["number"],
             r.get("issued"), r.get("amount_cents"))
            for k, r in all_rows(db) if r["provider"] == "windtre"
            and (r.get("document") or k in db.get("removed", {}))}


def attachment(body, limit):
    files = body.get("attachments")
    if body.get("truncated") is not False or not isinstance(files, list) or len(files) != 1:
        raise portals.DocumentContentUnavailable("Missing or ambiguous attachment")
    item = files[0]
    content = item.get("base64Content")
    if (item.get("type") != "application/pdf" or not isinstance(content, str)
            or len(content) > 4 * ((limit + 2) // 3)):
        raise portals.DocumentContentUnavailable("Invalid attachment")
    try:
        pdf = base64.b64decode(content, validate=True)
    except ValueError:
        raise portals.DocumentContentUnavailable("Invalid encoding") from None
    if len(pdf) > limit or not pdf.startswith(b"%PDF-") or not pdf.rstrip().endswith(b"%%EOF"):
        raise portals.DocumentContentUnavailable("Invalid PDF")
    return pdf


@asynccontextmanager
async def transport(token, authorization):
    import aiohttp
    headers = {"Accept": "application/json, text/javascript, */*; q=0.01", "Origin": ORIGIN, "Referer": ORIGIN + "/"}
    headers["Authorization"] = client_authorization(authorization)
    async with aiohttp.ClientSession(headers=headers,
                                     json_serialize=lambda obj: json.dumps(obj, separators=(",", ":")),
                                     cookie_jar=aiohttp.DummyCookieJar(),
                                     timeout=aiohttp.ClientTimeout(total=25)) as session:
        async def request(method, url, limit, **kwargs):
            if not url.startswith(billing.BASE + "/"):
                raise billing.BillingError("invalid_destination")
            async with session.request(method, url, allow_redirects=False, **kwargs) as res:
                if res.status != 200:
                    return res.status, {}
                buf = bytearray()
                async for chunk in res.content.iter_chunked(65536):
                    if len(buf) + len(chunk) > limit:
                        raise billing.BillingError("oversize")
                    buf.extend(chunk)
                return res.status, json.loads(buf)

        async def post(url, payload):
            data = {"mToken": token}
            if payload is not None:
                data["payload"] = payload
            return await request("POST", url, 2_000_000, json=data)

        async def get(url, limit):
            return await request("GET", url, 4 * ((limit + 2) // 3) + 65536)

        yield post, get


class Windtre:
    provider = "windtre"

    def __init__(self, post, get, selected, today, known=()):
        self.post, self.get = post, get
        self.selected, self.today, self.known = selected, today, known

    async def bills(self):
        data = await billing.history(self.post, self.selected, self.today)
        rows = [(issued, kind, point, number, cents)
                for (kind, point), bills in data.items()
                for number, (issued, cents) in bills.items()]
        for issued, kind, point, number, cents in sorted(rows, reverse=True):
            if (kind, point, number, issued, cents) not in self.known:
                yield portals.RemoteBill(point, kind, number, number, cents, issued=issued)

    async def download(self, bill, *, max_bytes):
        ref = await billing.search(self.post, bill.contract, bill.number)
        if ref is None:
            raise portals.DocumentUnavailable(404)
        url = billing.BASE + "/document/download/" + billing.identifier(ref)
        status, data = await self.get(url, max_bytes)
        if status in (404, 410):
            raise portals.DocumentUnavailable(status)
        return attachment(billing.unpack(status, data), max_bytes)


async def sync(coordinator, source, secret, today, stats, *, sid=SID):
    points = local_points(coordinator.db)
    selected = [points.get(sid) for sid in source["selected"]]
    if not selected or None in selected or [list(p) for p in selected] != secret["points"]:
        raise billing.BillingError("selection_changed")
    seen = get_seen(coordinator.db, sid)
    async with transport(secret["token"], secret["authorization"]) as (post, get):
        client = Windtre(post, get, selected, today, existing(coordinator.db))
        async for uid, record, pdf in portals.pull(client, seen, isolate_invalid=True, stats=stats):
            await asyncio.sleep(2)
            if record is None:
                continue
            if find_supply(coordinator.db["supplies"], record) not in source["selected"]:
                raise billing.BillingError("selection_changed")
            await coordinator._receive(sid, source, uid, record, pdf)
    if stats.get("validation_errors"):
        raise billing.BillingError("document_mismatch")
