"""Verifica MyAQP nel browser locale o su un HAR. Non ripete richieste registrate."""
import argparse
from collections import deque
import select
import sys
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
    from .myaqp import PORTAL, save_pdf, profile_path, portal_page
else:
    from aqp_test_locale import portal, response_body
    from aqp_har_riepilogo import LOGIN_METHODS, body_object
    from myaqp import PORTAL, save_pdf, profile_path, portal_page

from _aqp_local.aqp_schema import BillingSchema, SUPPLIES, HISTORY, PDF
from _aqp_local.portals import validate_document
from _aqp_local.supplies import normalize_contract


def official(url):
    parts = urlsplit(url)
    return (parts.scheme == "https" and parts.hostname in {"my.aqp.it", "www.my.aqp.it"}
            and parts.username is None and parts.port in (None, 443))


def endpoint(url):
    return official(url) and urlsplit(url).path.rstrip("/") == urlsplit(portal.ENDPOINT).path


def enter_pressed():
    if not sys.stdin.isatty():
        return False
    try:
        return bool(select.select([sys.stdin], [], [], 0)[0] and sys.stdin.readline())
    except (OSError, ValueError):
        return False


class Check:
    def __init__(self):
        self.report = {"http": {}, "forniture": 0, "righe": 0, "pdf_verificati": 0}
        self.sample = None
        self.opener = None
        self.open_key = None
        self.pending = deque()
        self.download = None
        self.routes = self.report["post_percorso"] = dict(standard=0, apex=0, aura=0,
            altro_myaqp=0, esterno=0, metodi_fuori_percorso=0)
        self.counts = self.report["eventi"] = dict(richieste=0, post=0, endpoint=0,
            risposte=0, json_assente=0, altri_metodi=0, download=0, fallite=0)
        self.stop_at = float("inf")
        self.schema = None
        self.bills = {}
        self.pdf_key = None
        self.pdf = None

    def observe(self, body, status, read):
        method = (body or {}).get("method")
        if method not in (*LOGIN_METHODS, SUPPLIES, HISTORY, PDF):
            return
        self.report["http"][method] = status
        if method in LOGIN_METHODS:
            return  # Never read login responses or retain login parameters.
        self.pdf_key = None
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
            self.pdf_key = (bill.contract, bill.number)
            self.pdf = pdf
            self.report["pdf_verificati"] += 1
            self.report["esito"] = "contratto_e_numero_pdf_verificati"

    def requested(self, request):
        self.counts["richieste"] += 1
        if request.method == "POST":
            self.counts["post"] += 1
            if not official(request.url):
                self.routes["esterno"] += 1
                return
            parts = urlsplit(request.url).path.lower().split("/")
            if endpoint(request.url):
                self.counts["endpoint"] += 1
                self.routes["standard"] += 1
            elif "apex" in parts:
                self.routes["apex"] += 1
            elif "aura" in parts:
                self.routes["aura"] += 1
            else:
                self.routes["altro_myaqp"] += 1

    def failed(self, request):
        if request.method == "POST" and endpoint(request.url):
            self.counts["fallite"] += 1

    def downloaded(self, download):
        self.counts["download"] += 1
        self.stop_at = time.monotonic() + 10
        self.download = download

    def inspect_download(self):
        # A browser download alone is never sufficient for import.
        if self.download is None or self.pdf or self.counts["download"] != 1:
            return
        self.report["file_browser"] = "non_verificato"
        try:
            if not official(self.download.page.url):
                return
            path = self.download.path()
            if not path or not 0 < path.stat().st_size <= portal.MAX_PDF:
                return
            raw = path.read_bytes()
            if not raw.startswith(b"%PDF-") or not raw.rstrip().endswith(b"%%EOF"):
                return
            from _aqp_local.parsers import parse_pdf
            record = parse_pdf(raw)
            if (record.get("provider") != "aqp" or record.get("utility") != "water"
                    or not record.get("contract_id") or not record.get("number")):
                return
            self.report["file_browser"] = "pdf_aqp_letto"
            contract = normalize_contract(record["contract_id"])
            number = str(record["number"])
            matches = [bill for (key, n), bill in self.bills.items()
                       if key == contract and number.isdigit() and n.lstrip("0") == number.lstrip("0")]
            if len(matches) == 1:
                validate_document("aqp", matches[0], raw)
                self.report["file_browser"] = "corrisponde_allo_storico"
        except Exception:
            return

    def response(self, response):
        request = response.request
        if request.method != "POST" or not official(request.url):
            return
        self.counts["risposte"] += 1
        try:
            body = body_object({"text": request.post_data})
            if not body:
                self.counts["json_assente"] += 1
                return
            method = body.get("method")
            if not endpoint(request.url):
                if method not in (*LOGIN_METHODS, SUPPLIES, HISTORY, PDF):
                    self.counts["altri_metodi"] += 1
                    return
                self.routes["metodi_fuori_percorso"] += 1
            if method in LOGIN_METHODS:
                self.report["http"][method] = response.status
            elif method in (SUPPLIES, HISTORY, PDF):
                # Drain in arrival order outside the Playwright callback.
                self.pending.append((body, response))
            else:
                self.counts["altri_metodi"] += 1
        except Exception:
            self.report["lettura_incompleta"] = True

    def drain(self):
        while self.pending and not self.pdf:
            body, response = self.pending.popleft()
            self.observe(body, response.status, response.body)
            if body["method"] == PDF:
                self.stop_at = min(self.stop_at, time.monotonic() + 3)


def offline(path, indices):
    if path.stat().st_size > 250_000_000:
        raise ValueError()
    entries = json.loads(path.read_text(encoding="utf-8-sig"))["log"]["entries"]
    if not 1 <= indices[0] < indices[1] < indices[2] <= len(entries):
        raise ValueError()
    check = Check()
    del check.report["eventi"], check.report["post_percorso"]
    for i, entry in enumerate(entries, 1):
        req = entry["request"]
        if req["method"] != "POST" or not endpoint(req["url"]):
            continue
        body = body_object(req.get("postData") or {})
        if body and (body.get("method") in LOGIN_METHODS or i in indices):
            check.observe(body, entry["response"]["status"], lambda: response_body(entry))
    return check


def login_visible(pages):
    return any(official(page.url) and page.locator("input[type=password]:visible").count()
               for page in pages)


def session_result(first, again):
    if "loginUser" in again.report["http"]:
        return "nuovo_login_osservato"
    if again.schema and first.schema:
        return ("stesse_forniture" if again.schema.records == first.schema.records
                else "forniture_diverse")
    if again.report.get("modulo_login_visibile"):
        return "modulo_login_visibile"
    return "inconcludente"


def check_home(tab, first):
    """Observe only this tab, never count background traffic from the signed-in page."""
    probe = Check()
    tab.on("response", probe.response)
    try:
        tab.goto(PORTAL, wait_until="domcontentloaded", timeout=45000)
        deadline = time.monotonic() + 25
        login_since = None
        while time.monotonic() < deadline:
            probe.drain()
            visible = login_visible([tab])
            probe.report["modulo_login_visibile"] = visible
            login_since = (login_since or time.monotonic()) if visible else None
            if probe.schema or "loginUser" in probe.report["http"]:
                break
            if login_since and time.monotonic() - login_since >= 10:
                break
            tab.wait_for_timeout(250)
        probe.drain()
        return session_result(first, probe)
    finally:
        tab.remove_listener("response", probe.response)


def compare_tabs(context, first):
    tabs = [tab for tab in context.pages if official(tab.url) and not login_visible([tab])]
    if len(tabs) != 1:
        return {"esito": "scheda_iniziale_ambigua"}
    original = tabs[0]
    other = context.new_page()
    try:
        result = {"nuova_scheda": check_home(other, first)}
    finally:
        other.close()
    if result["nuova_scheda"] not in ("forniture_diverse", "nuovo_login_osservato"):
        result["scheda_originale"] = check_home(original, first)
    return result


def session_test(pw, profile, executable):
    print("Prima finestra. Accedi se necessario e apri le forniture. Non scaricare PDF.", flush=True)
    first = visit(pw, profile, executable=executable, mode="prima")
    print(json.dumps({"prima": first.report}, indent=2), flush=True)
    if not first.schema:
        return 1
    print("Seconda finestra. Non inserire credenziali. Se sei già dentro, apri le forniture. "
          "Se vedi il login attendi la chiusura automatica.", flush=True)
    visible = visit(pw, profile, executable=executable, mode="visibile")
    result = session_result(first, visible)
    print(json.dumps({"riapertura_visibile": result, "eventi_visibile": visible.report}, indent=2),
          flush=True)
    if result in ("nuovo_login_osservato", "forniture_diverse"):
        return 2
    print("Verifica senza finestra in corso…", flush=True)
    hidden = visit(pw, profile, True, executable, mode="automatica")
    automatic = session_result(first, hidden)
    print(json.dumps({"riapertura_automatica": automatic, "eventi_automatici": hidden.report},
                     indent=2), flush=True)
    return 0 if automatic == "stesse_forniture" else 2


def visit(pw, profile, restart=False, executable=None, *, mode=None):
    check = Check()
    if not executable and not Path(pw.chromium.executable_path).is_file():
        executable = shutil.which("chromium") or shutil.which("google-chrome")
    context = pw.chromium.launch_persistent_context(profile / "browser", headless=restart,
                                                   executable_path=executable)
    try:
        context.on("request", check.requested)
        context.on("response", check.response)
        context.on("requestfailed", check.failed)
        def watch(tab):
            tab.on("download", check.downloaded)
        for tab in context.pages:
            watch(tab)
        context.on("page", watch)
        page = portal_page(context)
        if not restart:
            page.bring_to_front()
        page.goto(PORTAL, wait_until="domcontentloaded", timeout=45000)
        deadline = time.monotonic() + (35 if restart else 90 if mode == "visibile" else 300)
        login_since = ready_since = None
        next_update = time.monotonic() + 5
        while time.monotonic() < deadline and context.pages:
            check.drain()
            if mode:
                now = time.monotonic()
                visible = login_visible(context.pages)
                check.report["modulo_login_visibile"] = visible
                login_since = (login_since or now) if visible else None
                ready_since = (ready_since or now) if check.schema else None
                if ready_since and now - ready_since >= 3:
                    break
                if mode not in ("prima", "schede") and login_since and not check.schema and now - login_since >= 10:
                    break
            elif (restart and check.schema) or check.pdf or time.monotonic() >= check.stop_at:
                break
            if not restart and time.monotonic() >= next_update:
                print(json.dumps({"progresso": check.report}), flush=True)
                next_update = time.monotonic() + 15
            if not restart and enter_pressed():
                break
            try:
                context.pages[0].wait_for_timeout(250)
            except Exception:
                if context.pages:
                    raise
                break
        check.drain()
        check.inspect_download()
        if mode == "schede" and check.schema:
            context.remove_listener("response", check.response)
            print("Controllo automatico delle due schede. Non intervenire.", flush=True)
            check.report["confronto"] = compare_tabs(context, check)
    finally:
        context.close()
    return check


def wait_for_data(page, check, ready, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        check.drain()
        if ready():
            return True
        page.wait_for_timeout(250)
    return False


CONTROLS = ("button,a,[role=button],[role=link],lightning-button-icon,lightning-icon,"
            "[data-action],[onclick],img,svg,[title],[aria-label],[tabindex='0'],"
            "[class*='download' i],[class*='scarica' i],[class*='pdf' i]")

# Return indices and counters only. Keep page text and identifiers out of diagnostics.
SCAN = r"""(elements, numbers) => {
    const result = {visibili:0, con_numero:0, download:0, pdf:0, esclusi:0,
                    riconosciuti:0, index:-1, row:-1};
    const known = new Map(numbers.map((n,i) => [n.replace(/^0+(?=\d)/,''), i]));
    const parent = el => el.parentElement || el.getRootNode().host;
    const action = 'button,a,[role=button],[role=link],lightning-button-icon,[onclick],[data-action]';
    const attrs = el => ['title','alt','aria-label','data-action','name','icon-name',
        'data-key','class','href','xlink:href'].map(k => el.getAttribute(k)||'').join(' ');
    const rows = new Map();
    function rowFor(el) {
        for (let p=parent(el), depth=0; p && depth<12; p=parent(p),depth++) {
            if (p.matches('body,main,table,tbody,[role=grid]')) break;
            if (!rows.has(p)) {
                const text = p.innerText || p.textContent || '';
                const ids = new Set((text.match(/\d+/g)||[]).map(n =>
                    known.get(n.replace(/^0+(?=\d)/,''))).filter(i => i !== undefined));
                rows.set(p, ids);
            }
            const ids = rows.get(p);
            if (ids.size>1 || (!ids.size && p.matches('tr,[role=row],li,article'))) return -1;
            if (ids.size===1 && (p.matches('tr,[role=row],li,article') ||
                (p.innerText||p.textContent||'').length < 800)) return [...ids][0];
        }
        return -1;
    }
    for (const [index,el] of elements.entries()) {
        const rect = el.getBoundingClientRect();
        if (!rect.width || !rect.height || getComputedStyle(el).visibility!=='visible') continue;
        result.visibili++;
        let root = el;
        for (let p=el,i=0; p && i<6; p=parent(p),i++) {
            if (p.matches(action)) { root=p; break; }
            if (p.matches('tr,td,li,[role=row]')) break;
        }
        if (root.matches(':disabled,[aria-disabled=true],button[type=submit]') ||
            (root.tagName==='BUTTON' && root.form && root.type==='submit')) continue;
        const link = root.closest('a[href]');
        if (link && (link.protocol!=='https:' || link.origin!==location.origin)) continue;
        const text = (root.innerText || root.textContent || '').trim();
        if (text.length>150) continue;
        const labels = [text,root.getAttribute('title'),root.getAttribute('aria-label')];
        const hints = [attrs(root),attrs(el),text,...Array.from(root.querySelectorAll(
            'svg,use,img,lightning-icon,[title],[alt],[aria-label]'), attrs)].join(' ')
            .replace(/([a-z])([A-Z])/g,'$1 $2').toLowerCase().replace(/[_-]/g,' ');
        if (/pagament|\bpaga|\bpay|bollettino|ricevuta|quietanza|avviso|modifica|elimina|invia|annulla|attiva|revoca|mandato|sollecito/.test(hints)) {
            result.esclusi++; continue;
        }
        const row = rowFor(root);
        if (row>=0) result.con_numero++;
        const download = /\b(download|scarica|scaricare)\b/.test(hints);
        const pdf = /\bpdf\b/.test(hints);
        if (download) result.download++;
        if (pdf) result.pdf++;
        const explicit = labels.some(label => label &&
            /^(scarica|download|visualizza)( (il|la|in|copia|pdf|della))* (fattura|bolletta)( pdf)?$/i.test(label.trim().replace(/\s+/g,' ')));
        const docHint = /\b(fattura|bolletta|documento)\b/.test(hints);
        const simple = !text || /^(download|scarica|pdf|visualizza)( pdf)?$/i.test(text);
        if (!explicit && !(row>=0 && (download || pdf) && (docHint || simple) &&
            (root.matches(action) || getComputedStyle(el).cursor==='pointer'))) continue;
        result.riconosciuti++;
        if (result.index<0 || (result.row<0 && row>=0)) {
            result.index=index; result.row=row;
        }
    }
    return result;
}"""


def invoice_control(page, check):
    controls = page.locator(CONTROLS)
    keys = list(check.bills)
    stats = controls.evaluate_all(SCAN, [number for _, number in keys])
    index, row = stats.pop("index"), stats.pop("row")
    check.report["controlli"] = {key: stats[key] for key in
        ("visibili", "con_numero", "download", "pdf", "esclusi", "riconosciuti")
        if type(stats.get(key)) is int}
    if index < 0:
        return None, None
    # Bind the click to the inspected DOM node even if the table reorders.
    handle = controls.nth(index).element_handle(timeout=1500)
    if not handle or not handle.is_visible() or not handle.is_enabled():
        return None, None
    single = handle.evaluate("(el, nums) => (" + SCAN + ")([el], nums)", [n for _, n in keys])
    if single["index"] != 0 or single["row"] != row:
        return None, None
    return handle, keys[row] if row >= 0 else None


# Install only after a validated statement. Capture one explicit click, never
# input events. The descriptor lives only for this trial, outside the report.
DESCRIBE = r"""(el, numbers) => {
    const parent = p => p.parentElement || p.getRootNode().host;
    const clean = s => (s || '').trim().replace(/\s+/g,' ');
    const attrs = p => ['aria-label','title','alt','role','data-action','icon-name',
        'data-key','class','name'].map(k => clean(p.getAttribute(k)));
    const known = new Set(numbers.map(n => n.replace(/^0+(?=\d)/,'')));
    let row = null, path = [], action = null;
    for (let p=el; p && path.length<16; p=parent(p)) {
        if (p.matches('html,body,main,table,tbody,[role=grid]')) break;
        if (p.matches('input,textarea,select,[contenteditable=true],[aria-disabled=true],:disabled') ||
            (p.form && p.type==='submit')) return {state:'escluso'};
        if (p.matches('a[href]') && (p.protocol!=='https:' || p.origin!==location.origin))
            return {state:'link_esterno'};
        const text = clean(p.innerText || p.textContent);
        const ids = [...new Set((text.match(/\d+/g)||[]).map(n =>
            n.replace(/^0+(?=\d)/,'')).filter(n=>known.has(n)))];
        if (ids.length>1) break;
        if (ids.length===1 && text.length<1200) {
            row=ids[0];
            if (path.length) break;
        }
        if (p.matches('tr,li,article,[role=row]')) break;
        if (!action && (p.matches('button,a,[role=button],[role=link],[onclick],lightning-button-icon') ||
            getComputedStyle(p).cursor==='pointer')) action=p;
        const siblings = p.parentNode && p.parentNode.children;
        path.push([p.localName, siblings ? Array.from(siblings).indexOf(p) : -1,
            attrs(p), text.length<=90 ? text : '']);
    }
    const hints = JSON.stringify(path).toLowerCase();
    if (/paga|pagament|payment|bollettino|ricevuta|quietanza|avviso|modifica|elimina|invia|annulla|attiva|revoca|mandato|sollecito/.test(hints))
        return {state:'escluso'};
    if (!row) return {state:'numero_non_vicino'};
    if (!path.length || (!action && !/scarica|download|pdf/.test(hints)))
        return {state:'azione_incerta'};
    // The local path stops before the first container with the invoice
    // number. Repeated layouts can have identical buttons under different
    // containers. Remember only structural positions, never ancestor text.
    const branch = [];
    for (let p=el; p && p.localName && branch.length<40; p=parent(p)) {
        if (p.localName==='body' || p.localName==='html') break;
        const container = p.parentNode;
        if (!container || !container.children) break;
        const peers = Array.from(container.children).filter(c=>c.localName===p.localName);
        const position = peers.indexOf(p);
        if (position<0) break;
        branch.push([p.localName, position, peers.length, !!container.host]);
    }
    const icons = Array.from(el.querySelectorAll?.('svg use,svg path,img,lightning-icon') || [])
        .slice(0,8).map(icon => [icon.localName, clean(icon.getAttribute('icon-name')),
            clean(icon.getAttribute('d')).slice(0,512),
            clean(icon.getAttribute('href') || icon.getAttribute('xlink:href') ||
                icon.getAttribute('src')).split('?')[0].slice(0,256)]);
    return {state:'ok', row, path, branch, icons};
}"""

# Pointer clicks often land on a path inside an SVG. Prefer the actual
# control, but never walk out of the invoice cell to select a row action.
ANCHOR = r"""el => {
    let graphic = null;
    for (let p=el,i=0; p && i<8; p=p.parentElement || p.getRootNode().host,i++) {
        if (p.matches('tr,td,li,article,[role=row],[role=cell],body,html')) break;
        if (p.matches('button,a,[role=button],[role=link],[onclick],lightning-button-icon')) return p;
        if (p.localName==='svg') graphic=p;
    }
    return graphic || el;
}"""

ARM = r"""numbers => {
    let descriptor = null;
    function learn(event) {
        if (!event.isTrusted || event.button!==0) return;
        const el = event.composedPath().find(p => p instanceof Element);
        if (!el) return;
        const anchor = (ANCHOR)(el);
        descriptor = (DESCRIBE)(anchor, numbers);
        if (descriptor.state==='ok' && anchor.getBoundingClientRect) {
            const rect = anchor.getBoundingClientRect();
            const x = (event.clientX - rect.left) / rect.width;
            const y = (event.clientY - rect.top) / rect.height;
            if (x>=0 && x<1 && y>=0 && y<1)
                descriptor.point = {x,y,tag:el.localName};
        }
        window.removeEventListener('click', learn, true);
    }
    window.addEventListener('click', learn, true);
    return () => descriptor;
}""".replace("DESCRIBE", DESCRIBE).replace("ANCHOR", ANCHOR)

FIND = r"""({sample,numbers,diagnose=false}) => {
    const found = [], seen = new Set();
    const stats = {visibili:0, nella_riga:0, esatti:0, stabili:0, esclusi:0,
                   duplicati_dom:0, stessa_icona:0, stesso_ramo:0,
                   senza_numero:0, azione_incerta:0, percorso_diverso:0};
    const equal = (a,b) => JSON.stringify(a)===JSON.stringify(b);
    const stable = path => path.map(([tag,pos,attrs,text]) => {
        const a = attrs.slice();
        a[7] = a[7].split(/\s+/).filter(c => c &&
            !/^(?:lwc-[a-z0-9]+|(?:is-|slds-is-)?(?:hover|active|focus|focused|pressed|selected))$/i.test(c)
        ).sort().join(' ');
        return [tag,pos,a,text];
    });
    const wanted = stable(sample.path);
    function scan(root) {
        for (const el of root.querySelectorAll('*')) {
            if (seen.has(el)) {
                if (el.localName===sample.path[0][0]) stats.duplicati_dom++;
                continue;
            }
            seen.add(el);
            if (el.shadowRoot) scan(el.shadowRoot);
            if (el.localName!==sample.path[0][0] || !el.getClientRects().length ||
                getComputedStyle(el).visibility!=='visible') continue;
            stats.visibili++;
            const candidate = (DESCRIBE)(el, numbers);
            if (candidate.state!=='ok') {
                if (candidate.state==='numero_non_vicino') stats.senza_numero++;
                else if (candidate.state==='azione_incerta') stats.azione_incerta++;
                else stats.esclusi++;
                continue;
            }
            if (candidate.row!==sample.row) continue;
            stats.nella_riga++;
            if (equal(candidate.path,sample.path)) stats.esatti++;
            if (equal(stable(candidate.path),wanted)) {
                stats.stabili++;
                if (!equal(candidate.icons,sample.icons)) continue;
                stats.stessa_icona++;
                const sameBranch = sample.branch.length > 0 && equal(candidate.branch,sample.branch);
                if (sameBranch) stats.stesso_ramo++;
                found.push({el,sameBranch});
            } else stats.percorso_diverso++;
        }
    }
    scan(document);
    // A duplicate must match the demonstrated branch. Never break ties
    // with query order or the first visible result.
    const eligible = stats.stabili > 1 ? found.filter(item=>item.sameBranch) : found;
    const element = eligible.length === 1 ? eligible[0].el : null;
    return diagnose ? {element,stats} : element;
}""".replace("DESCRIBE", DESCRIBE)


def learn_control(page, first):
    numbers = [n for _, n in first.bills]
    reader = page.evaluate_handle(ARM, numbers)
    try:
        print("ORA clicca una sola volta sul comando di download della prima fattura visibile.",
              flush=True)
        if not wait_for_data(page, first, lambda: first.pdf, 120):
            return "pdf_manuale_non_verificato"
        sample = reader.evaluate("read => read()")
    finally:
        reader.dispose()
    if sample and sample.get("state") in ("numero_non_vicino", "link_esterno") and first.pdf_key:
        return "usa_dettagli_fattura"
    if not sample or sample.get("state") != "ok":
        state = (sample or {}).get("state")
        return state if state in ("escluso", "link_esterno", "numero_non_vicino",
                                  "azione_incerta") else "clic_non_rilevato"
    if not first.pdf_key or sample["row"] != (first.pdf_key[1].lstrip("0") or "0"):
        return "riga_non_corrispondente"
    first.sample = sample
    return "ok"


def learned_control(page, check, first):
    numbers = [n for _, n in check.bills]
    args = {"sample": first.sample, "numbers": numbers, "diagnose": True}
    result = page.evaluate_handle(FIND, args)
    try:
        stats = result.evaluate("r => r.stats")
        report = check.report["controlli"] = {
            k: stats[k] for k in ("visibili", "nella_riga", "esatti", "stabili", "esclusi",
                                  "senza_numero", "azione_incerta", "percorso_diverso",
                                  "duplicati_dom", "stessa_icona", "stesso_ramo")
            if type(stats.get(k)) is int}
        handle = result.get_property("element")
    finally:
        result.dispose()
    element = handle.as_element()
    if element is None or not element.is_visible() or not element.is_enabled():
        report["stato"] = ("ambiguo" if report.get("stabili", 0) > 1 else
                           "non_interagibile" if element is not None else "assente")
        handle.dispose()
        return None, None
    # Recompute uniqueness and identity after the visibility checks.
    if not element.evaluate("(el,args) => (" + FIND + ")(args).element === el", args):
        report["stato"] = "cambiato"
        handle.dispose()
        return None, None
    report["stato"] = "univoco"
    return element, first.pdf_key


POSITION = r"""(el, point) => {
    const rect = el.getBoundingClientRect();
    const x = point.x * rect.width, y = point.y * rect.height;
    const px = rect.left + x, py = rect.top + y;
    let hit = document.elementFromPoint(px,py);
    const visited = new Set();
    while (hit && hit.shadowRoot && !visited.has(hit)) {
        visited.add(hit);
        const inner = hit.shadowRoot.elementFromPoint(px,py);
        if (!inner || inner===hit) break;
        hit = inner;
    }
    if (!hit || hit.localName!==point.tag || (ANCHOR)(hit)!==el) return null;
    const pos = {x:x-(el.clientLeft||0), y:y-(el.clientTop||0)};
    return pos.x>=0 && pos.y>=0 ? pos : null;
}""".replace("ANCHOR", ANCHOR)


def stable_control(page, check, first):
    # A partially rendered table can briefly contain just one of two copies.
    page.wait_for_timeout(2000)
    previous = None
    repeats = 0
    for _ in range(16):
        check.drain()
        if not official(page.url) or check.pdf or set(check.bills) != set(first.bills):
            return None, None
        target, key = learned_control(page, check, first)
        report = check.report["controlli"]
        signature = tuple(sorted(report.items()))
        repeats = repeats + 1 if signature == previous else 1
        previous = signature
        report["letture_stabili"] = repeats
        if target is not None:
            if repeats >= 3:
                return target, key
            target.dispose()
        page.wait_for_timeout(500)
    return None, None


def watch_click(page, check):
    stats = check.report["dopo_clic"] = dict(popup=0, richieste_pdf=0, fallite_pdf=0)
    def is_document(request):
        if request.method != "POST" or not official(request.url):
            return False
        try:
            return (body_object({"text": request.post_data}) or {}).get("method") == PDF
        except Exception:
            return False

    def track(tab):
        def requested(req):
            if is_document(req):
                stats["richieste_pdf"] += 1
        def failed(req):
            if is_document(req):
                stats["fallite_pdf"] += 1
        tab.on("request", requested)
        tab.on("requestfailed", failed)

    def popup(tab):
        stats["popup"] += 1
        track(tab)
        tab.on("download", check.downloaded)
        def document(response):
            if is_document(response.request):
                check.response(response)
        tab.on("response", document)
    track(page)
    page.on("popup", popup)
    return stats


# An invoice card consists of a summary followed by a collapsible details
# panel. "CLICK HERE" is meaningful only in the invoice download field.
CARD = r"""({numbers, wanted, opener=null, clicked=null}) => {
    const clean = s => String(s || '').replace(/\s+/g,' ').trim();
    const text = el => clean(el.innerText || el.textContent);
    const parent = el => el.parentElement || el.getRootNode()?.host;
    const canon = n => n.replace(/^0+(?=\d)/,'');
    const known = numbers.map(canon);
    const heading = /^(?:invoice number|numero (?:fattura|bolletta))\s*:\s*(\d+)$/i;
    const field = /^(?:download invoice|scarica (?:la )?(?:fattura|bolletta)|download fattura)\s*:?\s*(?:click here|clicca qui)$/i;
    const links = [], headers = [], seen = new Set(), clipped = [];
    // A collapsed accordion can leave its children with normal client
    // rects even though a zero-height ancestor clips the entire panel.
    function folded(el) {
        const rect = el.getClientRects()[0];
        if (!rect || !rect.height) return true;
        const x = rect.left + rect.width/2, y = rect.top + rect.height/2;
        for (let p=parent(el); p && p!==document.body && p!==document.documentElement; p=parent(p)) {
            if (p.hidden || p.inert || p.getAttribute('aria-hidden')==='true') return true;
            const style = getComputedStyle(p);
            if (style.display==='contents') continue;
            const box = p.getBoundingClientRect();
            if (/^(hidden|clip)$/.test(style.overflowY) && (y<box.top || y>=box.bottom)) return true;
            if (/^(hidden|clip)$/.test(style.overflowX) && (x<box.left || x>=box.right)) return true;
        }
        return false;
    }
    function scan(root) {
        for (const el of root.querySelectorAll('*')) {
            if (seen.has(el)) continue;
            seen.add(el);
            if (el.shadowRoot) scan(el.shadowRoot);
            if (!el.getClientRects().length || getComputedStyle(el).visibility!=='visible') continue;
            const label = text(el);
            if (label.length>100) continue;
            const match = heading.exec(label);
            if (match && known.includes(canon(match[1])) &&
                !el.closest('input,label,select,a[href],form button[type=submit],[role=checkbox],[aria-disabled=true]'))
                headers.push([el,known.indexOf(canon(match[1]))]);
            if (!el.matches('a,button,[role=link],[role=button]') ||
                !/^(?:click here|clicca qui)$/i.test(label) ||
                el.matches(':disabled,[aria-disabled=true]') || (el.form && el.type==='submit')) continue;
            const href = clean(el.getAttribute('href'));
            // Permit only a no-op placeholder, never evaluate an href.
            if (href && !/^javascript:\s*void\s*\(\s*0\s*\)\s*;?$/i.test(href) &&
                !(el.protocol==='https:' && el.origin===location.origin)) continue;
            let paired = false;
            for (let p=parent(el),i=0; p && i<18; p=parent(p),i++) {
                const value = text(p);
                if (!paired && field.test(value)) paired = true;
                if (!paired || value.length>1800) continue;
                const ids = [...new Set((value.match(/\d+/g)||[]).map(canon).filter(n=>known.includes(n)))];
                if (ids.length>1) break;
                if (ids.length===1 && /(?:invoice number|numero (?:fattura|bolletta))/i.test(value)) {
                    (folded(el) ? clipped : links).push([el,known.indexOf(ids[0])]);
                    break;
                }
            }
        }
    }
    scan(document);
    const row = wanted>=0 ? wanted : (headers[0]?.[1] ?? links[0]?.[1] ?? -1);
    const downloads = links.filter(x=>x[1]===row);
    const titles = headers.filter(([el,id])=>id===row &&
        !headers.some(([other])=>other!==el && el.contains(other)));
    const info = {titoli:titles.length, link_fattura:downloads.length,
                  nascosti:clipped.filter(x=>x[1]===row).length, row};
    if (downloads.length===1) return {node:downloads[0][0], info:{...info,action:'scarica'}};
    const hidden = clipped.filter(x=>x[1]===row);
    // Follow the composed tree, including slotted content and shadow hosts.
    function chain(el) {
        const path = [];
        for (let p=el; p && path.length<48 && !path.includes(p); p=p.assignedSlot || parent(p))
            path.push(p);
        return path;
    }
    // The portal already renders a dedicated download anchor in the closed
    // invoice card. Use its component boundary, never the first list index.
    if (!clicked && !downloads.length && hidden.length===1) {
        const link = hidden[0][0];
        const ancestors = chain(link);
        const list = ancestors.findIndex(p=>p.localName==='c-a-q-p_-p-c_selectable-card-list');
        const panel = list>2 ? ancestors[list-2] : null;
        const scope = ancestors.slice(0,list);
        if (panel && link.localName==='a' &&
            /^javascript:\s*void\s*\(\s*0\s*\)\s*;?$/i.test(clean(link.getAttribute('href'))) &&
            !scope.some(p=>p.matches('label,button,[role=checkbox],[aria-disabled=true],[inert]')) &&
            !/payment|paga ora|pay now|delete|elimina|modifica|annulla|revoca/i.test(
              ['title','aria-label','data-action'].map(k=>link.getAttribute(k)||'').join(' '))) {
            const ids = new Set((text(panel).match(/\d+/g)||[]).map(canon).filter(n=>known.includes(n)));
            const ownTitles = headers.filter(([el])=>chain(el).includes(panel));
            if (ids.size===1 && ids.has(known[row]) && ownTitles.length &&
                ownTitles.every(([,id])=>id===row)) {
                return {node:link,info:{...info,action:'link_dettagli'}};
            }
        }
    }
    const visible = titles.map(([el])=>el).filter(el=>!folded(el));
    info.visibili = visible.length;
    let choices = visible.filter(el=>!visible.some(other=>other!==el && chain(other).includes(el)));
    if (hidden.length===1 && choices.length>1) {
        const paths = choices.map(chain);
        for (const ancestor of chain(hidden[0][0])) {
            if (ancestor===document.body || ancestor===document.documentElement) break;
            const local = choices.filter((el,i)=>paths[i].includes(ancestor));
            if (local.length) {
                choices = local;
                break;
            }
        }
    }
    info.locali = choices.length;
    // Relate the demonstrated click to this card, not to the whole page.
    if (opener || clicked) {
        const miss = {node:null, info:{...info,action:'apertura_non_identificata'}};
        if (hidden.length!==1 || choices.length!==1) return miss;
        const titlePath = chain(choices[0]);
        const panelPath = chain(hidden[0][0]);
        const base = panelPath.findIndex(p=>titlePath.includes(p));
        if (base<0) return miss;
        // A separate expander may sit beside the block containing both
        // the invoice heading and its hidden PDF, not inside that block.
        const clickedPath = clicked ? chain(clicked) : [];
        const level = clicked ? panelPath.findIndex((p,i)=>i>=base && clickedPath.includes(p))
                              : base + opener.up;
        const card = panelPath[level];
        const reject = reason => ({...miss,reason});
        if (!card || card===document.body || card===document.documentElement ||
            level<base || level-base>8) return reject('fuori_scheda');
        const ids = new Set((text(card).match(/\d+/g)||[]).map(canon).filter(n=>known.includes(n)));
        if (ids.size>1 || headers.some(([el,id])=>id!==row && chain(el).includes(card)))
            return reject('piu_fatture');
        function signature(el) {
            const route = chain(el);
            const end = route.indexOf(card);
            if (end<1) return null;
            const parts = [];
            for (const p of route.slice(0,end)) {
                if (p.matches('input,select,textarea,label,[role=checkbox],:disabled,[aria-disabled=true]') ||
                    (p.form && p.type==='submit')) return null;
                if (p.matches('a[href]') && !/^(?:#|javascript:\s*void\s*\(\s*0\s*\)\s*;?)$/i.test(
                    clean(p.getAttribute('href')))) return null;
                const marks = ['role','aria-label','title','icon-name','data-action'].map(k=>clean(p.getAttribute(k)));
                const label = text(p);
                if (/pagamento|paga ora|pay now|delete|elimina|modifica|annulla|revoca|download invoice/i.test(
                    marks.join(' ')+' '+label)) return null;
                const siblings = Array.from(p.parentNode.children).filter(x=>x.localName===p.localName);
                parts.push([p.localName,siblings.indexOf(p),siblings.length,marks,label.length<80?label:'']);
            }
            return parts;
        }
        if (clicked) {
            const path = signature(clicked);
            return path ? {node:null,info,learned:{path,up:level-base}} : reject('elemento_escluso');
        }
        const matches = [];
        for (const el of seen) {
            if (el.localName!==opener.path[0][0] || !el.getClientRects().length ||
                getComputedStyle(el).visibility!=='visible' || folded(el)) continue;
            if (JSON.stringify(signature(el))===JSON.stringify(opener.path)) matches.push(el);
        }
        info.comandi = matches.length;
        return matches.length===1 ? {node:matches[0],info:{...info,action:'espandi'}} : miss;
    }
    // A title and its nested spans may all refer to the same toggle.
    const toggles = new Set();
    for (const el of choices) {
        for (const p of chain(el)) {
            if (p===document.body || p===document.documentElement ||
                p.matches('article,li,tr,[role=row],form')) break;
            if (p.matches('label,input,a[href],[role=checkbox],:disabled,[aria-disabled=true]') ||
                (p.form && p.type==='submit')) break;
            if (p.matches('[aria-expanded=false],summary,button,[role=button],[onclick]')) {
                if (!p.querySelector('input,[role=checkbox],a[href]') &&
                    !p.matches('[aria-expanded=true]') &&
                    !/(?:payment|paga|elimina|remove|delete|annulla)/i.test(text(p)))
                    toggles.add(p);
                break;
            }
        }
    }
    info.comandi = toggles.size;
    if (!downloads.length && hidden.length<=1 && choices.length) {
        if (toggles.size===1) return {node:[...toggles][0], info:{...info,action:'espandi'}};
        if (choices.length===1) return {node:choices[0], info:{...info,action:'espandi'}};
    }
    return {node:null, info:{...info,action:row<0?'assente':'ambiguo'}};
}"""


ARM_PANEL = r"""args => {
    let sample = null, reason = 'nessun_evento';
    function listen(event) {
        if (!event.isTrusted || event.button!==0) return;
        if (event.type==='pointerdown') sample=null;
        if (sample) return;
        const clicked = event.composedPath().find(p=>p instanceof Element);
        if (!clicked) return;
        try {
            const result = (CARD_SCAN)({...args,clicked});
            if (result.learned) sample=result.learned;
            else reason=result.reason || (result.info.action==='scarica' ? 'gia_aperto' : 'scheda_ambigua');
        } catch { reason='lettura_elemento'; }
    }
    const names = ['pointerdown','click'];
    for (const name of names) window.addEventListener(name,listen,true);
    return () => {
        for (const name of names) window.removeEventListener(name,listen,true);
        return {sample,reason};
    };
}""".replace("CARD_SCAN", CARD)


def learn_opener(page, first):
    keys = list(first.bills)
    args = {"numbers": [n for _, n in keys], "wanted": -1}
    info = page.evaluate("a=>("+CARD+")(a).info", args)
    if info["action"] == "link_dettagli":
        return "link_gia_identificato"
    if info["row"] < 0 or info["action"] != "espandi":
        return "serve_prima_fattura_chiusa"
    args["wanted"] = info["row"]
    reader = page.evaluate_handle(ARM_PANEL, args)
    try:
        print("ORA apri solo i dettagli della prima fattura. Non scaricare il PDF.", flush=True)
        for _ in range(240):
            page.wait_for_timeout(500)
            first.drain()
            if not official(page.url) or list(first.bills) != keys or first.pdf:
                return "storico_cambiato"
            info = page.evaluate("a=>("+CARD+")(a).info", args)
            if info["action"] == "scarica":
                result = reader.evaluate("read => read()")
                if not result["sample"]:
                    reason = result["reason"]
                    if reason in ("fuori_scheda", "piu_fatture", "elemento_escluso", "gia_aperto",
                                  "scheda_ambigua", "nessun_evento", "lettura_elemento"):
                        return "apertura_non_associata_" + reason
                    return "apertura_non_associata"
                first.opener = result["sample"]
                first.open_key = keys[args["wanted"]]
                return "ok"
        return "dettagli_non_aperti"
    finally:
        reader.dispose()


def card_control(page, check, first):
    keys = list(check.bills)
    args = {"numbers": [n for _, n in keys], "wanted": -1}
    if first.opener:
        if first.open_key not in keys:
            return None, None
        args.update(wanted=keys.index(first.open_key), opener=first.opener)
    if first.pdf_key:
        if first.pdf_key not in keys:
            return None, None
        args["wanted"] = keys.index(first.pdf_key)
    expanded = False
    for attempt in range(24):
        page.wait_for_timeout(500)
        check.drain()
        if not official(page.url) or check.pdf or list(check.bills) != keys:
            return None, None
        try:
            check.step = "lettura_schede"
            result = page.evaluate_handle(CARD, args)
            try:
                check.step = "lettura_esito_schede"
                info = result.evaluate("r => r.info")
                row, action = info["row"], info["action"]
                check.report["controlli"] = dict(titoli=info["titoli"], link_fattura=info["link_fattura"],
                                                 link_nascosti=info.get("nascosti", 0),
                                                 titoli_visibili=info.get("visibili"),
                                                 titoli_locali=info.get("locali"),
                                                 comandi_apertura=info.get("comandi"),
                                             azione=action, espansione_eseguita=expanded)
                node = result.get_property("node").as_element() if action in ("espandi", "scarica", "link_dettagli") else None
            finally:
                result.dispose()
            if row < 0:
                if attempt >= 5 and args["wanted"] < 0:
                    return None, None
                continue
            args["wanted"] = row
            check.step = "verifica_comando"
            if not node or not node.is_visible() or not node.is_enabled():
                continue
            if action == "link_dettagli" and attempt < 3:
                continue
            if action == "espandi" and (expanded or attempt < 3):
                continue
            if not node.evaluate("(el,a) => (" + CARD + ")(a).node === el", args):
                continue
        except Exception as exc:
            if error_kind(exc) not in ("elemento_rimosso", "pagina_in_navigazione") or attempt == 23:
                raise
            check.report["riletture"] = check.report.get("riletture", 0) + 1
            continue
        if action in ("scarica", "link_dettagli"):
            return node, keys[row]
        if action == "espandi":
            check.step = "apertura_dettagli"
            node.evaluate("el => el.scrollIntoView({block:'center', inline:'nearest', behavior:'instant'})")
            page.wait_for_timeout(200)
            if not node.evaluate("(el,a) => {const r=(" + CARD +
                                 ")(a); return r.info.action==='espandi' && r.node===el}", args):
                continue
            node.click(timeout=8000)
            expanded = True
    return None, None


HIT_TEST = r"""el => {
    const rect = el.getClientRects()[0];
    if (!rect) return {state:'nascosto'};
    const x = rect.left + rect.width/2, y = rect.top + rect.height/2;
    let hit = document.elementFromPoint(x,y);
    const visited = new Set();
    while (hit && hit.shadowRoot && !visited.has(hit)) {
        visited.add(hit);
        const child = hit.shadowRoot.elementFromPoint(x,y);
        if (!child || hit===child) break;
        hit = child;
    }
    if (!hit) return {state:'fuori_schermo'};
    if (hit===el || el.contains(hit)) return {state:'libero'};
    if (hit.closest('dialog,[role=dialog],[aria-modal=true]')) return {state:'dialogo'};
    for (let p=hit;p;p=p.parentElement) {
        if (['sticky','fixed'].includes(getComputedStyle(p).position))
            return {state:'elemento_fisso'};
    }
    return {state:'sovrapposto'};
}"""


def prepare_card_click(page, check, target, key):
    keys = list(check.bills)
    if key not in keys:
        return False
    args = {"numbers": [n for _, n in keys], "wanted": keys.index(key)}
    report = check.report["controlli"]
    check.step = "verifica_clic_download"
    for alignment in ("center", "start", "end"):
        target.evaluate(" (el,block) => el.scrollIntoView({block,inline:'nearest',behavior:'instant'})",
                        alignment)
        for _ in range(6):
            page.wait_for_timeout(200)
            check.drain()
            if not official(page.url) or list(check.bills) != keys or check.pdf:
                return False
            point = target.evaluate(HIT_TEST)["state"]
            report["punto_clic"] = point
            if point == "libero":
                return target.evaluate("(el,a) => {const r=(" + CARD +
                                       ")(a); return r.info.action==='scarica' && r.node===el}", args)
    return False


ACTIVATE_DOWNLOAD = r"""(el,args) => {
    if (!el.isConnected || document.querySelector('dialog[open],[aria-modal=true]:not([hidden])'))
        return false;
    const verified = (CARD_SCAN)(args);
    if (verified.node!==el || verified.info.action!=='link_dettagli') return false;
    el.click();
    return true;
}""".replace("CARD_SCAN", CARD)


def automatic_invoice(page, check, first, history_url):
    check.step = "apertura_portale"
    page.goto(PORTAL, wait_until="domcontentloaded", timeout=45000)
    wait_for_data(page, check, lambda: check.schema, 25)
    check.report["accesso"] = session_result(first, check)
    if check.report["accesso"] != "stesse_forniture":
        return "accesso_non_verificato"
    check.bills.clear()
    check.report["righe"] = 0
    check.step = "apertura_storico"
    page.goto(history_url, wait_until="domcontentloaded", timeout=45000)
    if not wait_for_data(page, check, lambda: check.bills, 25):
        return "storico_non_caricato"
    if (not official(page.url) or session_result(first, check) != "stesse_forniture"
            or set(check.bills) != set(first.bills)):
        return "storico_diverso"
    return download_invoice(page, check, first)


def download_invoice(page, check, first):
    check.step = "ricerca_comando"
    check.report["storico_coincidente"] = True
    if first.sample:
        target, expected_key = stable_control(page, check, first)
    else:
        target, expected_key = card_control(page, check, first)
    if not first.sample and target is None and not first.pdf_key and check.report.get("controlli", {}).get("azione") == "assente":
        for _ in range(10):
            target, expected_key = invoice_control(page, check)
            if target is not None:
                break
            page.wait_for_timeout(500)
    if target is None:
        return "comando_non_univoco_o_cambiato" if first.sample else "comando_fattura_non_trovato"
    if not official(page.url):
        return "pagina_non_valida"
    check.drain()
    if check.pdf or set(check.bills) != set(first.bills):
        return "associazione_cambiata"
    if (check.report.get("controlli", {}).get("azione") == "scarica"
            and not prepare_card_click(page, check, target, expected_key)):
        return "link_non_interagibile"
    options = {}
    if first.sample and first.sample.get("point"):
        target.scroll_into_view_if_needed(timeout=5000)
        position = target.evaluate(POSITION, first.sample["point"])
        if not position:
            return "punto_clic_non_corrispondente"
        options["position"] = position
    stats = watch_click(page, check)
    stats["posizione_appresa"] = bool(options)
    check.step = "clic_download"
    if check.report.get("controlli", {}).get("azione") == "link_dettagli":
        check.step = "attivazione_link_dettagli"
        keys = list(check.bills)
        if expected_key not in keys or not official(page.url):
            return "associazione_cambiata"
        args = {"numbers": [n for _, n in keys], "wanted": keys.index(expected_key)}
        if not target.evaluate(ACTIVATE_DOWNLOAD, args):
            return "link_dettagli_non_confermato"
    else:
        target.click(timeout=10000, **options)
    check.step = "attesa_documento"
    if not wait_for_data(page, check, lambda: check.pdf, 25):
        check.inspect_download()
        stats["download"] = check.counts["download"]
        if PDF in check.report["http"]:
            return "risposta_pdf_non_verificata"
        if stats["richieste_pdf"]:
            return "richiesta_pdf_senza_risposta"
        return "nessuna_richiesta_pdf_osservata"
    if session_result(first, check) != "stesse_forniture" or set(check.bills) != set(first.bills):
        return "associazione_cambiata"
    if expected_key is not None and check.pdf_key != expected_key:
        return "fattura_diversa_dalla_riga"
    return "pdf_verificato_senza_login"


def error_kind(exc):
    # Match fixed categories locally. Never print Playwright call logs, URLs,
    # selectors, page content, file paths or exception messages.
    message = str(exc).lower()
    for needle, kind in (
        ("intercepts pointer events", "clic_ostruito"),
        ("not attached", "elemento_rimosso"), ("detached from", "elemento_rimosso"),
        ("execution context was destroyed", "pagina_in_navigazione"),
        ("cannot find context", "pagina_in_navigazione"),
        ("interrupted by another navigation", "navigazione_concorrente"),
        ("has been closed", "browser_chiuso"), ("target closed", "browser_chiuso"),
        ("not visible", "elemento_nascosto"), ("outside of the viewport", "fuori_schermo"),
        ("not stable", "elemento_in_movimento"), ("timeout", "tempo_scaduto"),
        ("net::err_", "rete"), ("syntaxerror", "sintassi_js"),
        ("typeerror", "tipo_js"), ("referenceerror", "riferimento_js"),
        ("executable doesn't exist", "browser_mancante"),
        ("processsingleton", "profilo_occupato"),
    ):
        if needle in message:
            return kind
    return "altro"


def failure_report(exc, check=None):
    line = None
    tb = exc.__traceback__
    while tb:
        if tb.tb_frame.f_code.co_filename == __file__:
            line = tb.tb_lineno
        tb = tb.tb_next
    safe_types = ("Error", "TimeoutError", "TargetClosedError", "ValueError",
                  "AttributeError", "TypeError", "KeyError", "IndexError", "OSError",
                  "RuntimeError", "FileNotFoundError", "PermissionError")
    name = type(exc).__name__
    report = dict(esito_sync="interrotta", errore=error_kind(exc),
                  tipo=name if name in safe_types else "Exception", riga_script=line,
                  passaggio=getattr(check, "step", "avvio"))
    if check is not None:
        for key in ("http", "forniture", "righe", "fase", "controlli", "dopo_clic", "riletture"):
            if key in check.report:
                report[key] = check.report[key]
    return report


def sync_test(pw, profile, executable, learn=False):
    check = Check()
    try:
        return run_sync_test(pw, profile, executable, learn, check)
    except Exception as exc:
        print(json.dumps(failure_report(exc, check), indent=2), flush=True)
        return 1


def run_sync_test(pw, profile, executable, learn, automatic_check):
    print("Apri nella scheda in primo piano lo storico di un contratto. "
          "Accedi solo se richiesto. Attendi le indicazioni nel terminale.", flush=True)
    first = Check()
    history_url = None
    for automatic in (False, True):
        automatic_check.step = "avvio_automatico" if automatic else "avvio_visibile"
        browser = pw.chromium.launch_persistent_context(profile / "browser",
            executable_path=executable, headless=automatic)
        try:
            page = portal_page(browser)
            check = automatic_check if automatic else first
            automatic_check.step = "preparazione_scheda" if automatic else "storico_manuale"
            page.on("response", check.response)
            page.on("download", check.downloaded)
            if automatic:
                outcome = automatic_invoice(page, check, first, history_url)
                if outcome == "pdf_verificato_senza_login":
                    check.history_url = history_url
                print(json.dumps({"esito_sync": outcome, "http": check.report["http"],
                                  "forniture": check.report["forniture"], "righe": check.report["righe"],
                                  "fase": check.report.get("fase"), "accesso": check.report.get("accesso"),
                                  "controlli": check.report.get("controlli"),
                                  "dopo_clic": check.report.get("dopo_clic"),
                                  "file_browser": check.report.get("file_browser")}, indent=2))
                return 0 if outcome == "pdf_verificato_senza_login" else 2
            page.bring_to_front()
            page.goto(PORTAL, wait_until="domcontentloaded", timeout=45000)
            if not wait_for_data(page, check, lambda: check.bills, 180):
                print("Storico non verificato.", json.dumps(check.report["http"]))
                return 1
            page.wait_for_timeout(1500)
            check.drain()
            if not official(page.url) or not check.bills or login_visible([page]):
                return 1
            history_url = page.url
            if learn == "apertura":
                outcome = learn_opener(page, first)
                print(json.dumps({"apertura_manuale": outcome}), flush=True)
                if outcome not in ("ok", "link_gia_identificato"):
                    return 1
            elif learn:
                outcome = learn_control(page, first)
                print(json.dumps({"comando_manuale": outcome}), flush=True)
                if outcome not in ("ok", "usa_dettagli_fattura"):
                    return 1
            print("Storico verificato. Prova automatica in corso…", flush=True)
        finally:
            # Preserve the original failure if closing the browser also fails.
            failing = sys.exc_info()[0] is not None
            try:
                browser.close()
            except Exception:
                if not failing:
                    automatic_check.step = "chiusura_browser"
                    raise


def profile_report(profile, root):
    def state(directory):
        if (directory / "browser" / "Default" / "Preferences").is_file():
            return "inizializzato"
        if (directory / "browser").is_dir():
            return "browser_presente"
        return "cartella_presente" if directory.is_dir() else "assente"

    legacy = root / "~" / "myaqp-private"
    return {"profilo_scelto": state(profile),
            "profilo_home": state(Path.home() / "myaqp-private"),
            "tilde_nel_repository": state(legacy),
            "usa_tilde_nel_repository": profile.resolve() == legacy.resolve()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--impara-apertura", action="store_true",
                        help="Con --test-sync mostra come aprire la prima fattura")
    parser.add_argument("--impara-download", action="store_true",
                        help="Con --test-sync riprova il comando di una fattura verificata manualmente")
    parser.add_argument("--test-sync", action="store_true",
                        help="Controlla un solo PDF in automatico senza importazione")
    parser.add_argument("--test-schede", action="store_true",
                        help="Confronta due schede prima della chiusura del browser")
    parser.add_argument("--test-sessione", action="store_true",
                        help="Confronta riapertura visibile e automatica senza scaricare documenti")
    parser.add_argument("--har", type=Path)
    parser.add_argument("--indici", type=int, nargs=3, default=[109, 116, 143])
    parser.add_argument("--profile", type=profile_path, default="~/myaqp-private")
    parser.add_argument("--controlla-profilo", action="store_true",
                        help="Controlla le directory senza avviare il browser o creare file")
    parser.add_argument("--inbox", type=Path, help="Cartella myaqp già montata, solo per la prova dal vivo")
    parser.add_argument("--chromium", help="Percorso del binario Chromium di sistema")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    if args.impara_apertura and (not args.test_sync or args.impara_download):
        parser.error("--impara-apertura richiede --test-sync senza --impara-download")
    if args.impara_download and not args.test_sync:
        parser.error("--impara-download richiede --test-sync")
    if args.test_sync and (args.test_schede or args.test_sessione or args.har or args.inbox or args.controlla_profilo):
        parser.error("Usa --test-sync separatamente dalle altre prove.")
    if args.test_schede and (args.test_sessione or args.har or args.inbox or args.controlla_profilo):
        parser.error("Usa --test-schede separatamente dalle altre prove.")
    if args.test_sessione and (args.har or args.inbox or args.controlla_profilo):
        parser.error("Usa --test-sessione separatamente da HAR, inbox e controllo del profilo.")
    if args.inbox and (args.har or args.inbox.name != "myaqp" or not args.inbox.is_dir()
                       or args.inbox.is_symlink()):
        parser.error("Usa una cartella myaqp esistente e montata, solo in modalità live.")
    if args.har:
        check = offline(args.har, args.indici)
        print(json.dumps({"offline": check.report}, indent=2))
        return int(not check.pdf)
    info = profile_report(args.profile, Path(__file__).resolve().parents[1])
    print(json.dumps({"profilo": info}, indent=2), flush=True)
    if args.controlla_profilo:
        return 0
    from playwright.sync_api import sync_playwright
    args.profile.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.profile.is_symlink() or args.profile.stat().st_mode & 0o077:
        parser.error("Usa una directory privata con permessi 700.")
    if args.test_sync:
        with sync_playwright() as pw:
            return sync_test(pw, args.profile, args.chromium, "apertura" if args.impara_apertura else args.impara_download)
    if args.test_schede:
        print("Accedi se necessario e apri le forniture. Poi lascia lavorare il browser.", flush=True)
        with sync_playwright() as pw:
            check = visit(pw, args.profile, executable=args.chromium, mode="schede")
        result = check.report.get("confronto", {"esito": "forniture_non_verificate"})
        print(json.dumps({"confronto": result}, indent=2))
        return 0 if result.get("nuova_scheda") == result.get("scheda_originale") == "stesse_forniture" else 2
    if args.test_sessione:
        with sync_playwright() as pw:
            return session_test(pw, args.profile, args.chromium)
    print("Accedi su MyAQP, apri lo storico e scarica una fattura entro 5 minuti. "
          "Dopo il download attendi 10 secondi. Premi Invio nel terminale per terminare prima.", flush=True)
    with sync_playwright() as pw:
        check = visit(pw, args.profile, executable=args.chromium)
        print(json.dumps({"live": check.report}, indent=2), flush=True)
        if not check.schema:
            return 1
        if args.inbox and check.pdf:
            saved = save_pdf(args.inbox, check.pdf)
            print("PDF depositato" if saved else "PDF già presente")
        again = visit(pw, args.profile, True, args.chromium)
        same = bool(again.schema and again.schema.records == check.schema.records)
        verified = same and "loginUser" not in again.report["http"]
        print(json.dumps({"riapertura": again.report, "accesso_senza_login_verificato": verified}, indent=2))
        if not check.pdf:
            return 1
        return 0 if verified else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ImportError:
        raise SystemExit("Installa Playwright con python -m pip install playwright.") from None
    except Exception as exc:
        print(json.dumps(failure_report(exc), indent=2))
        raise SystemExit(1) from None
