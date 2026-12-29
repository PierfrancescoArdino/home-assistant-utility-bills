"""Google Drive v3 destination for private invoice originals."""
import hashlib
import re
from .allocations import supplier_state

API = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER = "application/vnd.google-apps.folder"
FIELDS = "id,name,parents,md5Checksum,appProperties,trashed"


def folder_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", value):
        raise ValueError("Invalid Drive folder ID")
    return value


def route_scope(row, routes):
    invoice_scope = 'invoice:' + row.get('key', '')
    if row.get('key') and invoice_scope in routes:
        return invoice_scope
    sid = row.get("supply_id")
    if sid in routes:
        return sid
    pid = row.get("property_id")
    if pid and "property:" + pid in routes:
        return "property:" + pid
    return "*"


def valid_scope(db, scope):
    return (scope == "*" or scope in db["supplies"] or
            scope in {"property:"+p for p in db["properties"]} or
            (scope.startswith("invoice:") and scope[8:] in db["invoices"]))


def validate_path_template(value):
    """Literal relative folders and a small set of explicit placeholders."""
    if not isinstance(value, str) or len(value) > 250:
        raise ValueError("Invalid archive path")
    if not value:
        return value
    for part in value.split("/"):
        literal = re.sub(r"\{(?:year|category|utility|provider)\}", "value", part)
        if (not literal.strip() or literal.strip() in (".", "..") or
                re.search(r'[{}\\\x00-\x1f]', literal) or len(part) > 100):
            raise ValueError("Invalid archive folder or placeholder")
    return value


def archive_path(row, template):
    utility = row["utility"]
    category = {"electricity": "elettricità", "water": "acqua", "gas": "gas",
                "condominium": "condominio"}.get(utility, utility)
    values = {"year": row["period_end"][:4], "category": category,
              "utility": utility, "provider": row.get("provider", "")}
    result = re.sub(r"\{(year|category|utility|provider)\}", lambda m: values[m[1]], template)
    # Substituted supplier/utility values must not inject path separators.
    if any("/" in values[k] or "\\" in values[k] for k in values if "{"+k+"}" in template):
        raise ValueError("Invalid archive placeholder value")
    return validate_path_template(result)


MONTHS = ("gennaio","febbraio","marzo","aprile","maggio","giugno","luglio","agosto","settembre","ottobre","novembre","dicembre")
NAME_FIELDS = {"mese","anno","month","year","mm","provider","utility","category","number","issued","period_start","period_end"}


def original_filename(value):
    """Keep the original basename, not an attachment path."""
    if not isinstance(value, str) or not value.strip():
        return None
    name = value.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not name or len(name.encode("utf-8")) > 240 or re.search(r"[\x00-\x1f\x7f]", name):
        return None
    return name if name.lower().endswith(".pdf") else name + ".pdf"


def validate_filename_template(value):
    if not isinstance(value, str) or len(value.encode("utf-8")) > 200:
        raise ValueError("Invalid filename template")
    if not value:
        return value
    def replace(match):
        if match[1] not in NAME_FIELDS:
            raise ValueError("Unknown filename placeholder")
        return "value"
    literal = re.sub(r"\{([a-z_]+)\}", replace, value)
    if not literal.strip() or literal.strip() in (".", "..") or re.search(r'[/\\{}*?\x00-\x1f\x7f]', literal):
        raise ValueError("Invalid filename")
    return value


def desired_filename(row, routes):
    route = routes.get(route_scope(row, routes), {})
    template = route.get("filename_template", "")
    fallback = f"{row['issued']} {row['provider']} {row['number']}.pdf".replace("/", "-")
    if not template:
        return original_filename(row.get("original_filename")) or fallback
    end = row["period_end"]
    utility = row["utility"]
    category = {"electricity":"elettricità","gas":"gas","water":"acqua","condominium":"condominio"}.get(utility, utility)
    values = {"mese": MONTHS[int(end[5:7])-1], "anno": end[:4],
              "month": end[5:7], "mm": end[5:7], "year": end[:4],
              "provider": row["provider"], "utility": utility, "category": category,
              "number": row["number"], "issued": row["issued"],
              "period_start": row["period_start"], "period_end": end}
    def safe_value(match):
        return re.sub(r'[/\\{}*?\x00-\x1f\x7f]', "-", str(values[match[1]]))
    name = re.sub(r"\{([a-z_]+)\}", safe_value, validate_filename_template(template))
    if re.search(r"[/\\{}*?\x00-\x1f\x7f]", name) or not name.strip():
        raise ValueError("Invalid resolved filename")
    result = original_filename(name)
    if result is None:
        # Bound a long generated filename without losing its distinct identity.
        suffix = "-" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:12] + ".pdf"
        stem = re.sub(r"(?i)\.pdf$", "", name)
        result = stem.encode("utf-8")[:220].decode("utf-8", errors="ignore") + suffix
    return result


def historical_candidates(db, scope):
    """Previously unqueued originals affected by opting in to this route."""
    if not valid_scope(db, scope):
        raise ValueError("Unknown supply")
    for row in db["invoices"].values():
        sid = row.get("supply_id")
        if row["status"] == "excluded" or row.get("export_enabled") or sid in row.get("export_on_assignment", ()):
            continue
        if route_scope(row, {**db["drive_routes"], scope: True}) == scope:
            yield row


def desired(row, routes):
    scope = route_scope(row, routes)
    route = routes.get(scope)
    eligible = row.get("export_enabled") or row.get("supply_id") in row.get("export_on_assignment", ())
    eligible = eligible or scope in row.get("export_on_assignment", ())
    if not route or not eligible or row["status"] == "excluded":
        return None
    paid = supplier_state(row) == "paid"
    if route["criterion"] == "reimbursed":
        from .allocations import property_lines
        owed = [line for line in property_lines(row).values() if line["recoverable_cents"] > 0]
        paid = row["status"] == "approved" and bool(owed) and all(
            line["received_cents"] == line["recoverable_cents"] for line in owed)
    property_archive = route["criterion"].startswith("property:")
    if property_archive:
        from .allocations import property_lines
        pid = route["criterion"].split(":", 1)[1]
        share = property_lines(row).get(pid)
        if not share or share["recoverable_cents"] <= 0:
            return None
        paid = row["status"] == "approved" and share["received_cents"] >= share["recoverable_cents"]
    base = route["paid" if paid else "new"]
    template = route.get("path_template", "{category}/{year}" if property_archive else "")
    path = archive_path(row, template) if template else ""
    return f"{base}/{path}" if path else base


class DriveError(ValueError):
    pass


class DriveClient:
    def __init__(self, session):
        self.session = session

    async def request(self, method, url, *, allowed=(200,), **kwargs):
        response = await self.session.async_request(method, url, allow_redirects=False, **kwargs)
        async with response:
            if response.status not in allowed:
                raise DriveError(f"Drive returned HTTP {response.status}")
            if response.status in (404, 409):
                return None
            return await response.json()

    async def check_folder(self, fid):
        info = await self.request("GET", f"{API}/{folder_id(fid)}", params={
            "supportsAllDrives": "true", "fields": "mimeType,trashed,capabilities(canAddChildren)"})
        if info.get("trashed") or info.get("mimeType") != FOLDER or not info.get("capabilities", {}).get("canAddChildren"):
            raise DriveError("Choose a writable Drive folder")

    async def resolve_destination(self, path, reserve):
        parent, *parts = path.split("/")
        for name in parts:
            safe_name = name.replace("\\", "\\\\").replace("'", "\\'")
            query = (f"'{folder_id(parent)}' in parents and trashed = false and "
                     f"mimeType = '{FOLDER}' and name = '{safe_name}'")
            data = await self.request("GET", API, params={"q": query, "pageSize": 100,
                                      "fields": "incompleteSearch,nextPageToken,files(id)"})
            files = data.get("files", [])
            if len(files) > 1 or data.get("nextPageToken") or data.get("incompleteSearch"):
                raise DriveError(f"Cartella '{name}' mancante, non autorizzata o ambigua")
            if files:
                parent = files[0]["id"]
                continue
            fid = await reserve(parent, name, self)
            params = {"supportsAllDrives": "true", "fields": "id,name,parents,mimeType,trashed"}
            created = await self.request("POST", API, params=params, allowed=(200, 201, 409),
                json={"id": fid, "name": name, "parents": [parent], "mimeType": FOLDER})
            if created is None:
                created = await self.request("GET", f"{API}/{fid}", params=params)
            if (created.get("name") != name or parent not in created.get("parents", [])
                    or created.get("mimeType") != FOLDER or created.get("trashed")):
                raise DriveError(f"Controllare la cartella '{name}' in Drive")
            parent = created["id"]
        return parent

    async def generate_id(self):
        data = await self.request("GET", API + "/generateIds", params={"count": 1, "space": "drive"})
        return data["ids"][0]

    async def ensure(self, fid, parent, owner, name, payload):
        params = {"supportsAllDrives": "true", "fields": FIELDS}
        url = f"{API}/{fid}"
        info = await self.request("GET", url, params=params, allowed=(200,404))
        if info is None:
            info = await self.request("POST", API, params=params, allowed=(200,201,409),
                json={"id": fid, "name": name, "parents": [parent], "mimeType": "application/pdf",
                      "appProperties": {"utility_bills": owner}})
            if info is None:
                info = await self.request("GET", url, params=params)
        if info.get("trashed") or info.get("appProperties", {}).get("utility_bills") != owner:
            raise DriveError("The remote file was removed or its ownership marker differs")
        checksum = hashlib.md5(payload, usedforsecurity=False).hexdigest()
        if info.get("md5Checksum") != checksum:
            if info.get("md5Checksum") not in (None, hashlib.md5(b"", usedforsecurity=False).hexdigest()):
                raise DriveError("The remote PDF was changed; review it before retrying")
            info = await self.request("PATCH", f"{UPLOAD}/{fid}", params={**params,"uploadType":"media"},
                                      data=payload, headers={"Content-Type":"application/pdf"})
            if info.get("md5Checksum") != checksum:
                raise DriveError("Drive checksum mismatch")
        if info.get("name") != name:
            info = await self.request("PATCH", url, params=params, json={"name": name})
            if info.get("name") != name:
                raise DriveError("Drive filename mismatch")
        if parent not in info.get("parents", []):
            args = {**params, "addParents":parent}
            if info.get("parents"):
                args["removeParents"] = ",".join(info["parents"])
            await self.request("PATCH", url, params=args, json={})
