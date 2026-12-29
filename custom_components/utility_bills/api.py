"""Admin-only WebSocket API. The frontend module is public code, never invoice data."""
import base64
from copy import deepcopy
from homeassistant.util import dt as dt_util
from .forecast import forecasts
import binascii
import hashlib
from io import BytesIO
from pathlib import Path
import voluptuous as vol
from pypdf import PdfReader
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from .management import query
from .exporter import drive_entry
from .parsers import parse_pdf
from .supplies import normalize_contract, find_supply
from .provider_ui import enrich_list

DOMAIN='utility_bills'
MAX_UPLOAD=5_000_000
MAX_PDF=15_000_000

def _coordinator(hass):
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.data.get("kind") != "drive" and entry.state == ConfigEntryState.LOADED and getattr(entry,'runtime_data',None):
            return entry.runtime_data
    raise ValueError('Utility Bills is not loaded')

def _read_pdf(directory, key, filename):
    expected=hashlib.sha256(key.encode()).hexdigest()+'.pdf'
    if filename!=expected:
        raise ValueError('Invalid document reference')
    path=directory / expected
    if path.is_symlink() or path.stat().st_size>MAX_PDF:
        raise ValueError('Invalid or oversized document')
    payload=path.read_bytes()
    if not payload.startswith(b'%PDF-'):
        raise ValueError('Document is not a PDF')
    return base64.b64encode(payload).decode('ascii')

def _decode_pdf(encoded):
    if len(encoded)>((MAX_UPLOAD+2)//3)*4:
        raise ValueError('Upload exceeds 5 MB')
    try:
        payload=base64.b64decode(encoded,validate=True)
        if len(payload)>MAX_UPLOAD or not payload.startswith(b'%PDF-'):
            raise ValueError('Invalid PDF or upload exceeds 5 MB')
        reader=PdfReader(BytesIO(payload))
        if reader.is_encrypted or not len(reader.pages):
            raise ValueError('Encrypted or empty PDF')
        return payload
    except Exception as exc:
        raise ValueError('Invalid or unsupported PDF') from exc

def _fail(connection,msg,exc):
    # No raw file paths, credentials, or traceback in API errors.
    connection.send_error(msg['id'],'operation_failed',str(exc) if isinstance(exc,ValueError) else 'Operation failed; refresh and check the integration')

payment_schema = vol.Schema({vol.Required("date"):str, vol.Required("amount_cents"):int,
                             vol.Optional("note",default=""):str, vol.Optional("property_id"):str})
rule_schema = vol.Schema({vol.Required("mode"):vol.In(("equal","percent","millesimi")), vol.Required("effective"):str,
                          vol.Optional("external",default=False):bool, vol.Required("members"):vol.All([
                              {vol.Required("property_id"):str, vol.Required("weight"):vol.Any(str,int,float),
                               vol.Required("recover"):vol.Any(str,int,float)}], vol.Length(min=1,max=500))})

@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required('type'): 'utility_bills/list',
    vol.Optional('status',default='active'):vol.In(('active','all','outstanding','review','approved','excluded','archive','removed')),
    vol.Optional('supply',default=''):str,
    vol.Optional('property_id',default=''):str,
    vol.Optional('year',default=''):vol.All(str,vol.Match(r'^(?:\d{4})?$')),
    vol.Optional('search',default=''):vol.All(str,vol.Length(max=150)),
    vol.Optional('offset',default=0):vol.All(int,vol.Range(min=0)),
    vol.Optional('limit',default=20):vol.All(int,vol.Range(min=1,max=100)),
})
@websocket_api.async_response
async def ws_list(hass,connection,msg):
    try:
        c=_coordinator(hass)
        async with c.lock:
            result=query(c.db,**{k:msg[k] for k in ('status','supply','year','search','property_id','offset','limit')})
            enrich_list(c.db, result, msg["property_id"])
            if not msg["property_id"]:
                result["forecasts"] = forecasts(c.db, hass, dt_util.now())
            result["candidates"] = list(c.db.get("candidates", {}))
            result["drive_routes"] = c.db.get("drive_routes", {})
            result["drive_path_configurable"] = True
            result["drive_filename_configurable"] = True
            result["contacts"] = c.db.get("property_contacts", {})
            result["drive_connected"] = drive_entry(hass) is not None
        connection.send_result(msg['id'],result)
    except (ValueError,KeyError) as exc:
        _fail(connection,msg,exc)

@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required('type'):'utility_bills/detail',
    vol.Required('invoice'):vol.All(str,vol.Length(max=250)),
})
@websocket_api.async_response
async def ws_detail(hass,connection,msg):
    try:
        c=_coordinator(hass)
        async with c.lock:
            row=c.db['invoices'].get(msg['invoice']) or c.db['removed'][msg['invoice']]
            result={k:row.get(k,[]) for k in ('audit','payments','supplier_payments')}
        connection.send_result(msg['id'],result)
    except (ValueError,KeyError) as exc:
        _fail(connection,msg,exc)

@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required('type'):'utility_bills/change',
    vol.Required('invoice'):vol.All(str,vol.Length(max=250)),
    vol.Required('operation'):vol.In(('review','payment','supplier_payment','split','allocation','archive','unarchive','remove','restore')),
    vol.Required('revision'):vol.All(int,vol.Range(min=0)),
    vol.Optional('data',default={}):dict,
})
@websocket_api.async_response
async def ws_change(hass,connection,msg):
    try:
        schemas={
            'review':vol.Schema({vol.Required('decision'):vol.In(('review','approved','excluded'))}),
            'payment':payment_schema,
            'supplier_payment':payment_schema,
            'split':rule_schema,
            'allocation':vol.Schema({vol.Optional('supply_id'):str,vol.Optional('percent'):vol.Any(str,int,float),vol.Optional('apply_rule',default=False):bool}),
            'remove':vol.Schema({vol.Required('confirm'):bool}),
        }
        data=schemas.get(msg['operation'],vol.Schema({}))(msg['data'])
        await _coordinator(hass).manage(msg['invoice'],msg['operation'],data,connection.user.id,msg['revision'])
        connection.send_result(msg['id'],{})
    except (ValueError,KeyError,TypeError,ArithmeticError,vol.Invalid,OSError) as exc:
        _fail(connection,msg,exc)

@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required('type'):'utility_bills/pdf',
    vol.Required('invoice'):vol.All(str,vol.Length(max=250)),
})
@websocket_api.async_response
async def ws_pdf(hass,connection,msg):
    try:
        c=_coordinator(hass)
        async with c.lock:
            row=c.db['invoices'].get(msg['invoice']) or c.db['removed'][msg['invoice']]
            encoded=await hass.async_add_executor_job(_read_pdf,c.directory,msg['invoice'],row.get('document'))
        connection.send_result(msg['id'],{'base64':encoded})
    except (ValueError,KeyError,OSError) as exc:
        _fail(connection,msg,exc)

@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required('type'):'utility_bills/manual',
    vol.Required('data'):vol.Schema({
        vol.Required('provider'):str,vol.Required('utility'):str,vol.Required('number'):str,
        vol.Required('issued'):str,vol.Required('due'):str,vol.Required('period_start'):str,
        vol.Required('period_end'):str,vol.Required('amount'):str,
        vol.Optional('supply_id'):str, vol.Optional('due_amount'):str, vol.Optional('contract_id',default=''):str,vol.Optional('percent',default=''):str,
        vol.Optional('property_id',default=''):str,
    }),
    vol.Optional('pdf'):str, vol.Optional('candidate'):str, vol.Optional('original_name'):str,
})
@websocket_api.async_response
async def ws_manual(hass,connection,msg):
    try:
        pdf=await hass.async_add_executor_job(_decode_pdf,msg['pdf']) if 'pdf' in msg else None
        key=await _coordinator(hass).add_manual(msg['data'],pdf,connection.user.id,msg.get("candidate"),msg.get("original_name"))
        connection.send_result(msg['id'],{'invoice':key})
    except (ValueError,KeyError,TypeError,OSError) as exc:
        _fail(connection,msg,exc)

@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"):"utility_bills/preview_pdf", vol.Required("pdf"):str})
@websocket_api.async_response
async def ws_preview(hass, connection, msg):
    try:
        pdf = await hass.async_add_executor_job(_decode_pdf, msg["pdf"])
        row = await hass.async_add_executor_job(parse_pdf, pdf)
        row["matched_supply"] = find_supply(_coordinator(hass).db["supplies"], row)
        connection.send_result(msg["id"], row)
    except Exception:
        connection.send_error(msg["id"], "unknown_layout", "Enter the fields manually; the PDF can still be attached")


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"):"utility_bills/candidate_pdf", vol.Required("candidate"):str})
@websocket_api.async_response
async def ws_candidate(hass, connection, msg):
    try:
        c = _coordinator(hass)
        ref = msg["candidate"]
        encoded = await hass.async_add_executor_job(_read_pdf, c.directory, "candidate/"+ref, c.db["candidates"][ref])
        connection.send_result(msg["id"], {"base64":encoded})
    except (ValueError, KeyError, OSError) as exc:
        _fail(connection,msg,exc)


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"):"utility_bills/rule", vol.Required("supply_id"):str,
                                 vol.Required("data"):rule_schema, vol.Required("revision"):int})
@websocket_api.async_response
async def ws_rule(hass, connection, msg):
    try:
        await _coordinator(hass).set_rule(msg["supply_id"], msg["data"], msg["revision"])
        connection.send_result(msg["id"], {})
    except (ValueError, KeyError) as exc:
        _fail(connection,msg,exc)


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"):"utility_bills/drive_picker"})
@websocket_api.async_response
async def ws_picker(hass, connection, msg):
    try:
        entry = drive_entry(hass)
        if entry is None:
            raise ValueError("Connect Google Drive first")
        await entry.runtime_data.async_ensure_token_valid()
        connection.send_result(msg["id"], {"token":entry.runtime_data.token["access_token"],
            "key":entry.data["picker_key"], "project":entry.data["project_number"]})
    except Exception:
        connection.send_error(msg["id"],"drive_auth","Reconnect Google Drive")


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "utility_bills/drive_preview", vol.Required("scope"): str})
@websocket_api.async_response
async def ws_drive_preview(hass, connection, msg):
    from .drive import historical_candidates
    try:
        c = _coordinator(hass)
        async with c.lock:
            rows = list(historical_candidates(c.db, msg["scope"]))
            preview = {"count": len(rows), "waiting_pdf": sum(not row.get("document") for row in rows)}
        connection.send_result(msg["id"], preview)
    except ValueError as exc:
        _fail(connection, msg, exc)


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "utility_bills/drive_export_invoice",
                                 vol.Required("invoice"): str})
@websocket_api.async_response
async def ws_drive_export_invoice(hass, connection, msg):
    try:
        await _coordinator(hass).enable_invoice_export(msg["invoice"])
        connection.send_result(msg["id"], {})
    except Exception as exc:
        _fail(connection, msg, exc)


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"):"utility_bills/drive_route", vol.Required("scope"):str,
                                 vol.Required("new"):str, vol.Required("paid"):str, vol.Required("criterion"):str,
                                 vol.Optional("history",default=False):bool, vol.Optional("path_template"):str, vol.Optional("filename_template"):str})
@websocket_api.async_response
async def ws_drive(hass, connection, msg):
    try:
        await _coordinator(hass).configure_drive(*(msg[k] for k in ("scope","new","paid","criterion","history")), path_template=msg.get("path_template"), filename_template=msg.get("filename_template"))
        connection.send_result(msg["id"], {})
    except Exception as exc:
        _fail(connection,msg,exc)

@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"):"utility_bills/attach", vol.Required("invoice"):str,
                                 vol.Required("revision"):int, vol.Required("pdf"):str, vol.Optional("original_name"):str})
@websocket_api.async_response
async def ws_attach(hass, connection, msg):
    try:
        pdf = await hass.async_add_executor_job(_decode_pdf, msg["pdf"])
        await _coordinator(hass).attach_original(msg["invoice"], msg["revision"], pdf, connection.user.id, msg.get("original_name"))
        connection.send_result(msg["id"], {})
    except (ValueError, KeyError, OSError) as exc:
        _fail(connection,msg,exc)

@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "utility_bills/drive_folders"})
@websocket_api.async_response
async def ws_drive_folders(hass, connection, msg):
    from .drive import API, FOLDER, DriveClient
    try:
        entry = drive_entry(hass)
        if entry is None:
            raise ValueError("Connect Google Drive first")
        client = DriveClient(entry.runtime_data)
        params = {"q": f"trashed = false and mimeType = '{FOLDER}'", "pageSize": 1000,
                  "fields": "nextPageToken,files(id,name,parents,capabilities(canAddChildren))"}
        folders = []
        while True:
            page = await client.request("GET", API, params=params)
            folders.extend(page.get("files", []))
            if not page.get("nextPageToken"):
                break
            params["pageToken"] = page["nextPageToken"]
        by_id = {f["id"]: f for f in folders}
        choices = []
        for folder in folders:
            if not folder.get("capabilities", {}).get("canAddChildren"):
                continue
            names, seen, current = [], set(), folder
            while current and current["id"] not in seen:
                names.append(current["name"])
                seen.add(current["id"])
                current = next((by_id[p] for p in current.get("parents", []) if p in by_id), None)
            choices.append({"id": folder["id"], "name": " / ".join(reversed(names))})
        connection.send_result(msg["id"], sorted(choices, key=lambda x: x["name"].casefold()))
    except Exception as exc:
        _fail(connection, msg, exc)


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "utility_bills/property_contact",
                                  vol.Required("property_id"): str, vol.Required("phone"): str})
@websocket_api.async_response
async def ws_contact(hass, connection, msg):
    import re
    from copy import deepcopy
    c = _coordinator(hass)
    pid = msg["property_id"]
    phone = re.sub(r"[ +()-]", "", msg["phone"])
    if pid not in c.db["properties"] or (phone and not re.fullmatch(r"[1-9][0-9]{6,14}", phone)):
        connection.send_error(msg["id"], "invalid_contact", "Check property and international phone number")
        return
    async with c.lock:
        updated = deepcopy(c.db)
        updated.setdefault("property_contacts", {})[pid] = phone
        await c.commit(updated)
    connection.send_result(msg["id"], {})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "utility_bills/aqp_check",
    vol.Required("supply_id"): str,
})
@websocket_api.async_response
async def ws_aqp_check(hass, connection, msg):
    from .aqp_setup import check_local
    c = _coordinator(hass)
    try:
        # The coordinator publishes copy-on-write snapshots. Do not lock while reading PDFs.
        counts = await hass.async_add_executor_job(check_local, c.db, c.directory, [msg["supply_id"]])
    except (ValueError, KeyError):
        connection.send_error(msg["id"], "unknown_supply", "Unknown AQP supply")
        return
    connection.send_result(msg["id"], counts)


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "utility_bills/forecast_meter",
    vol.Required("supply"): str,
    vol.Required("entity"): str,
})
@websocket_api.async_response
async def ws_forecast_meter(hass, connection, msg):
    try:
        c = _coordinator(hass)
        sid, entity = msg["supply"], msg["entity"]
        async with c.lock:
            updated = deepcopy(c.db)
            meters = updated.setdefault("forecast_meters", {})
            if entity:
                unit = {"electricity": "kWh", "gas": "Smc"}.get(updated["supplies"][sid]["utility"])
                state = hass.states.get(entity)
                if (not unit or not entity.startswith("sensor.") or not state
                        or state.attributes.get("unit_of_measurement") != unit):
                    raise ValueError("Invalid monthly meter")
                if meters.get(sid, {}).get("entity") != entity:
                    meters[sid] = dict(entity=entity, unit=unit, samples={},
                                       partial_until=dt_util.now().strftime("%Y-%m"))
            else:
                meters.pop(sid, None)
            await c.commit(updated)
        connection.send_result(msg["id"], {"enabled": bool(entity)})
    except (ValueError, KeyError) as exc:
        _fail(connection, msg, exc)


def register(hass):
    for handler in (ws_forecast_meter,ws_aqp_check,ws_contact,ws_list,ws_detail,ws_change,ws_pdf,ws_manual,ws_preview,ws_candidate,ws_rule,ws_picker,ws_drive,ws_drive_preview,ws_drive_folders,ws_drive_export_invoice,ws_attach):
        websocket_api.async_register_command(hass,handler)
