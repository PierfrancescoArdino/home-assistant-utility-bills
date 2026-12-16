"""Experimental, read-only browser connector for the owner's My Edison account.

No credentials, CAPTCHA solutions, cookies, or tokens are exported or replayed.
Use a dedicated local browser profile; authenticate interactively in setup.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
from collections import Counter
from datetime import date
from queue import Queue, Empty
from threading import Thread
from urllib.parse import urlsplit, parse_qs

HOME = "https://www.edisonenergia.it/my-edison/home"
HOST = "www.edisonenergia.it"
HISTORY_PAGE = "https://www.edisonenergia.it/my-edison/e-wallet/storico-pagamenti"
MAX_BYTES = 15_000_000
MAX_DOWNLOADS = 20
MAX_JSON_INSPECT = 2_000_000
MAX_JSON_RESPONSES = 150
PRIVATE_PATH = re.compile(r"auth|login|logout|oauth|token|password|captcha|session|profile|profilo|clienti|credential", re.I)
SECRET_KEY = re.compile(r"password|passwd|token|secret|authorization|cookie|captcha|credential|session", re.I)


def on_portal(url: str) -> bool:
    try:
        p = urlsplit(url)
        return (p.scheme == "https" and p.hostname == HOST
                and p.port in (None, 443) and p.username is None and p.password is None)
    except ValueError:
        return False


def portal_page(url: str) -> bool:
    if not on_portal(url):
        return False
    p = urlsplit(url)
    return p.path.startswith("/my-edison/") and not p.query and not p.fragment


def category(url: str, method: str) -> str | None:
    """Classify only read-only JSON requests; never collect login/profile traffic."""
    if method != "GET" or not on_portal(url):
        return None
    parts = urlsplit(url).path.lower().split("/")
    if any(p in {"login", "logout", "auth", "oauth", "token", "getprofile", "clienti"} for p in parts):
        return None
    if re.fullmatch(r"/api-b2c/verifiche/v1/recuperoListaBollette/[0-9]{1,32}", urlsplit(url).path):
        return "bills"
    if "contratti" in parts:
        return "contracts"
    if any(p in {"bills", "bolletta", "bollette", "fatture", "fattura"} for p in parts):
        return "bills"
    if any(p in {"consumi", "consumo", "consumption", "consumptions"} for p in parts):
        return "consumption"
    if any(p in {"letture", "lettura", "readings", "meter-readings"} for p in parts):
        return "readings"
    if any(p in {"pagamenti", "payments", "payment"} for p in parts):
        return "payments"
    return None


OBSERVED_LISTS = {
    "contratti": ("contracts", {"codicecontratto", "pod", "pdr", "stato",
                               "tipocontratto", "nomeofferta", "freqfatturazione",
                               "datainiziofornitura", "datafinefornitura"}),
    "bollette": ("bills", {"numerobolletta", "importototale", "consumo", "dataemissione",
                          "datascadenza", "datapagamento", "statobolletta", "codicecontratto",
                          "periodocompetenzainizio", "periodocompetenzafine",
                          "importoaperto", "metodopagamento", "codicecontrattocommodity",
                          "importopagamento", "addebitoricorrenteko", "numeropianorateizzazione",
                          "flagfatturascontoaggiuntivo",
                          "pod", "pdr", "unitamisura", "unitofmeasure", "unita", "unit", "valuta", "currency"}),
}


def bill_request_contract(url):
    """Extract only the contract identifier from the observed read-only route."""
    if not url or not on_portal(url):
        return None
    match = re.fullmatch(r"/api-b2c/verifiche/v1/recuperoListaBollette/([0-9]{1,32})", urlsplit(url).path)
    return match.group(1) if match else None


def project_observed_lists(payload, request_url=None):
    """Retain only observed contract and invoice fields from known list shapes."""
    if not isinstance(payload, dict):
        return []
    header = payload.get("_header")
    if isinstance(header, dict) and "stato" in header and header["stato"] != 0:
        return []
    output = []
    for key, rows in payload.items():
        name = re.sub(r"[_\- ]", "", key).lower()
        if name not in OBSERVED_LISTS or not isinstance(rows, list):
            continue
        category_name, allowed = OBSERVED_LISTS[name]
        projected = []
        for row in rows:
            if not isinstance(row, dict):
                projected.append(None)
                continue
            fields = {}
            conflict = False
            for field, value in row.items():
                normalized = re.sub(r"[_\- ]", "", field).lower()
                if normalized not in allowed:
                    continue
                # Preserve malformed types as invalid markers without storing nested data.
                if normalized == "flagfatturascontoaggiuntivo":
                    value = value if type(value) is bool else None
                else:
                    value = value if value is None or isinstance(value, str) else False
                if normalized in fields and fields[normalized] != value:
                    conflict = True
                    break
                fields[normalized] = value
            projected.append(None if conflict else fields)
        result = {name: projected}
        if name == "bollette":
            total = payload.get("numTotaleBollette")
            if type(total) is int and total >= 0:
                result["numtotalebollette"] = total
            # Preserve explicit response-level supply identifiers separately.
            # Do not assume a selected contract applies to every invoice.
            context = {}
            conflicts = set()
            for field, value in payload.items():
                normalized = re.sub(r"[_\- ]", "", field).lower()
                if normalized not in {"codicecontratto", "pod", "pdr"}:
                    continue
                if isinstance(value, str) and value.strip():
                    if normalized in context and context[normalized] != value:
                        conflicts.add(normalized)
                    context[normalized] = value
            for field in conflicts:
                context.pop(field, None)
            if context:
                result["supply_context"] = context
            contract_id = bill_request_contract(request_url)
            if contract_id:
                # Record provenance separately; never override payload identifiers.
                result["request_contract_id"] = contract_id
                params = parse_qs(urlsplit(request_url).query)
                for name, field in (("numPagina", "page_index"), ("numElemPagina", "page_size")):
                    values = params.get(name, [])
                    if len(values) == 1 and re.fullmatch(r"[0-9]{1,6}", values[0]):
                        result[field] = int(values[0])
                for name, field in (("inizioPeriodo", "period_start"), ("finePeriodo", "period_end")):
                    values = params.get(name, [])
                    if len(values) == 1 and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", values[0]):
                        try:
                            result[field] = date.fromisoformat(values[0]).isoformat()
                        except ValueError:
                            pass
        output.append((category_name, result))
    return output


def history_coverage(records):
    """Count observed pages per supply; no invoice identity reconciliation."""
    groups = {}
    for item in records:
        code = item.get("request_contract_id")
        index, size, total = (item.get(k) for k in ("page_index", "page_size", "numtotalebollette"))
        if not code or type(index) is not int or type(size) is not int or type(total) is not int:
            continue
        if index < 0 or size <= 0 or total < 0:
            continue
        start, end = item.get("period_start"), item.get("period_end")
        if not start or not end or start > end:
            continue
        group = groups.setdefault((code, start, end), {"totals": set(), "sizes": set(), "pages": {}})
        group["totals"].add(total)
        group["sizes"].add(size)
        group["pages"].setdefault(index, set()).add(len(item.get("bollette", [])))
    complete = 0
    for group in groups.values():
        if len(group["totals"]) != 1 or len(group["sizes"]) != 1:
            continue
        total, size = next(iter(group["totals"])), next(iter(group["sizes"]))
        expected = max(1, (total + size - 1) // size)
        if expected > MAX_JSON_RESPONSES or set(group["pages"]) != set(range(expected)):
            continue
        if all(counts == {min(size, max(0, total - index * size))}
               for index, counts in group["pages"].items()):
            complete += 1
    return {"supply_periods_observed": len(groups), "supply_periods_with_all_reported_pages": complete,
            "supply_periods_incomplete": len(groups) - complete}


def scrub(value):
    """Remove credential-like keys from local data snapshots, not just logs."""
    if isinstance(value, dict):
        return {key: scrub(item) for key, item in value.items()
                if not SECRET_KEY.search(key)}
    if isinstance(value, list):
        return [scrub(item) for item in value]
    return value


def atomic(path: Path, data: bytes):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def save_pdf(directory: Path, data: bytes) -> Path:
    if not data.startswith(b"%PDF-") or len(data) > MAX_BYTES:
        raise ValueError("Invalid invoice PDF")
    # The digest is only a collision-resistant transport filename. Utility
    # Bills alone decides invoice identity, allocation and reconciliation.
    target = directory / ("edison-" + hashlib.sha256(data).hexdigest() + ".pdf")
    if target.is_symlink() or not target.exists():
        atomic(target, data)
    return target


def write_json(path, data):
    atomic(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))


class Capture:
    def __init__(self, inbox):
        self.inbox = inbox
        self.records = {}
        self.denied = False
        self.pdf_count = 0
        self.errors = 0
        self.total_bytes = 0
        self.network = Counter()
        self.unclassified_json = 0
        self.inspected_json = 0
        self.inspected_bytes = 0
        self.pages_recorded = 0
        self.page_results = []
        self.last_data_activity = time.monotonic()
        self.document_probe = None
        self.click_recipes = {}

    def start_document_probe(self):
        self.document_probe = Counter()
        return self.pdf_count

    def finish_document_probe(self):
        result = dict(self.document_probe or {})
        self.document_probe = None
        return result

    def observe_page(self, page):
        if self.document_probe is not None:
            self.document_probe["new_pages"] += 1

    def response(self, response):
        method = response.request.method
        if not on_portal(response.url):
            return
        kind = category(response.url, method)
        mime = response.headers.get('content-type', '').lower()
        if self.document_probe is not None:
            mime_type = ("pdf" if "application/pdf" in mime else
                         "json" if "json" in mime else
                         "binary" if "octet-stream" in mime else "other")
            if getattr(response.request, 'resource_type', '') in ('xhr', 'fetch', 'document') or mime_type == "pdf":
                self.document_probe[f"{method}:{response.status}:{mime_type}"] += 1
            if response.status in (401, 403, 429) and "bolletta" in urlsplit(response.url).path.lower().split("/"):
                self.denied = True
            # An inline PDF returned by the official site during the explicit
            # invoice action is also an original document. Never replay requests.
            if response.status == 200 and mime_type == "pdf":
                try:
                    if int(response.headers.get("content-length", "0")) <= MAX_BYTES:
                        raw = response.body()
                        save_pdf(self.inbox, raw)
                        self.pdf_count += 1
                        self.document_probe["inline_pdf_saved"] += 1
                except Exception:
                    self.document_probe["inline_pdf_unavailable"] += 1
        if getattr(response.request, 'resource_type', '') in ('xhr', 'fetch') or kind:
            self.network[f'{method}:{response.status}'] += 1
            if method == 'GET' and ('json' in mime or kind):
                self.last_data_activity = time.monotonic()
            if not kind and method == 'GET' and 'json' in mime and response.status == 200:
                self.unclassified_json += 1

        if kind and response.status in (401, 403, 429):
            self.denied = True

    def request_finished(self, request):
        """Inspect completed same-origin read-only JSON, not login or profile data."""
        if request.method != "GET" or not on_portal(request.url):
            return
        if PRIVATE_PATH.search(urlsplit(request.url).path):
            return
        kind = category(request.url, request.method)
        if not kind and getattr(request, "resource_type", "") not in ("xhr", "fetch"):
            return
        try:
            response = request.response()
            if response is None or not on_portal(response.url):
                return
            if PRIVATE_PATH.search(urlsplit(response.url).path):
                return
            if response.status in (401, 403, 429):
                self.denied = True
                return
            if self.denied or response.status != 200 or "json" not in response.headers.get("content-type", "").lower():
                return
            if self.inspected_json >= MAX_JSON_RESPONSES or self.inspected_bytes >= 2 * MAX_BYTES:
                return
            if int(response.headers.get("content-length", "0")) > MAX_JSON_INSPECT:
                return
            raw = response.body()
            if len(raw) > MAX_JSON_INSPECT or self.inspected_bytes + len(raw) > 2 * MAX_BYTES:
                return
            self.inspected_json += 1
            self.inspected_bytes += len(raw)
            payload = json.loads(raw)
            observed = project_observed_lists(payload, request.url if request.url == response.url else None)
            for name, data in observed:
                self.records.setdefault(name, []).append(data)
            # Other previously recognized read-only categories stay best effort.
            if not observed and kind in ("consumption", "readings", "payments"):
                self.records.setdefault(kind, []).append(scrub(payload))
            if observed:
                self.last_data_activity = time.monotonic()
        except Exception:
            # Unknown or malformed responses should not compromise PDF delivery.
            if kind:
                self.errors += 1

    def download(self, download):
        probe = self.document_probe
        if probe is not None:
            probe["download_events"] += 1
        try:
            source = download.url.removeprefix("blob:")
            if not on_portal(source) or not on_portal(download.page.url):
                if probe is not None:
                    probe["download_origin_rejected"] += 1
                return
            if download.failure() is not None:
                if probe is not None:
                    probe["download_failed"] += 1
                self.errors += 1
                return
            path = download.path()
            if path and path.is_file() and path.stat().st_size <= MAX_BYTES:
                data = path.read_bytes()
                if data.startswith(b"%PDF-"):
                    save_pdf(self.inbox, data)
                    self.pdf_count += 1
                    if probe is not None:
                        probe["download_saved"] += 1
                elif probe is not None:
                    probe["download_not_pdf"] += 1
            elif probe is not None:
                probe["download_path_unavailable"] += 1
        except Exception:
            if probe is not None:
                probe["download_exception"] += 1
            self.errors += 1

    def summary(self):
        return {"categories": {k: len(v) for k, v in self.records.items()},
                "pdf_count": self.pdf_count, "errors": self.errors,
                "network": dict(self.network), "unclassified_json": self.unclassified_json,
                "inspected_json": self.inspected_json,
                "invoice_rows": sum(len(r.get("bollette", [])) for r in self.records.get("bills", [])),
                "pages_recorded": self.pages_recorded, "page_results": self.page_results,
                "history_coverage": history_coverage(self.records.get("bills", []))}


def interactive_input(browser, prompt):
    """Keep Playwright dispatching browser events while waiting for terminal input."""
    result = Queue(maxsize=1)
    def read():
        try:
            result.put((True, input(prompt)))
        except (EOFError, KeyboardInterrupt):
            result.put((False, ""))
    Thread(target=read, daemon=True).start()
    while True:
        try:
            ok, answer = result.get_nowait()
            if not ok:
                raise KeyboardInterrupt
            return answer
        except Empty:
            if not browser.pages:
                raise RuntimeError("Browser closed")
            browser.pages[-1].wait_for_timeout(200)


def auth_required(page):
    if not on_portal(page.url):
        return True
    if page.locator("input[type=password]:visible").count():
        return True
    return bool(page.locator(
        'iframe[title*="recaptcha" i]:visible, iframe[title*="challenge" i]:visible'
    ).count())


def wait_for_data(page, capture, previous_count, seconds=35):
    """Allow late JSON responses and stop on authentication challenges."""
    start = time.monotonic()
    deadline = start + seconds
    while time.monotonic() < deadline:
        if capture.denied or auth_required(page):
            return "auth_required"
        now = time.monotonic()
        received = sum(map(len, capture.records.values())) > previous_count
        if received and now - start >= 10 and now - capture.last_data_activity >= 5:
            return "ok"
        page.wait_for_timeout(250)
    if capture.denied or auth_required(page):
        return "auth_required"
    return "partial" if sum(map(len, capture.records.values())) > previous_count else "check_layout"


# Fixed labels only: diagnostics never output arbitrary account-specific text.
DOWNLOAD_LABELS = (
    "Bolletta sintetica", "Bolletta dettagliata",
    "Scarica bolletta", "Scarica la bolletta", "Scarica fattura",
    "Scarica la fattura", "Scarica PDF", "Scarica il PDF",
    "Scarica bolletta PDF", "Scarica bolletta in PDF",
    "Download bolletta", "Download PDF", "Scarica", "Download", "PDF",
    "Visualizza bolletta", "Visualizza fattura", "Dettaglio bolletta",
    "Dettagli", "Apri bolletta", "Vedi bolletta", "Altre azioni",
)


def download_controls(page):
    """Report counts of known visible controls without collecting page content."""
    result = {}
    for label in DOWNLOAD_LABELS:
        matches = page.get_by_role("button", name=label, exact=True).or_(
            page.get_by_role("link", name=label, exact=True))
        visible = sum(target.is_visible() for target in matches.all())
        titles = page.get_by_title(label, exact=True)
        visible_titles = sum(target.is_visible() for target in titles.all())
        visible_text = sum(target.is_visible() for target in page.get_by_text(label, exact=True).all())
        if visible or visible_titles or visible_text:
            result[label] = {"role_matches": visible, "title_matches": visible_titles,
                             "text_matches": visible_text}
    return result


WALLET_LABELS = ("Bolletta sintetica", "Bolletta dettagliata")


def visible_texts(root, label):
    return [item for item in root.get_by_text(label, exact=True).all() if item.is_visible()]


def wallet_history(page):
    """Locate only the payment history, never pending-payment controls."""
    headings = visible_texts(page, "Storico Pagamenti")
    if len(headings) != 1:
        return None
    for level in range(1, 10):
        scope = headings[0].locator(f"xpath=ancestor::*[{level}]")
        if scope.count() != 1:
            break
        if visible_texts(scope, "Da pagare"):
            break
        if visible_texts(scope, "Bolletta"):
            return scope
    return None


def wallet_control(header, label):
    """Find a visible PDF control in the same single-invoice accordion."""
    component = header.locator("xpath=ancestor::app-bill-contract[1]")
    if component.count() == 1:
        if len(visible_texts(component, "Bolletta")) != 1 or visible_texts(component, "Da pagare"):
            return None
        controls = visible_texts(component, label)
        return controls[0] if len(controls) == 1 else None
    for level in range(1, 12):
        scope = header.locator(f"xpath=ancestor::*[{level}]")
        if scope.count() != 1:
            break
        if len(visible_texts(scope, "Bolletta")) != 1 or visible_texts(scope, "Da pagare"):
            break
        controls = visible_texts(scope, label)
        if len(controls) == 1:
            return controls[0]
        if len(controls) > 1:
            break
    return None


def expand_wallet_row(page, header):
    """Use the verified Edison row structure; never click outside its header."""
    component = header.locator("xpath=ancestor::app-bill-contract[1]")
    if component.count() != 1:
        # Legacy semantic button markup, e.g. synthetic portal fixtures.
        if header.evaluate("(el) => el.tagName === 'BUTTON' || el.getAttribute('role') === 'button'"):
            header.click(timeout=10000)
            return True
        return False
    if len(visible_texts(component, "Bolletta")) != 1 or visible_texts(component, "Da pagare"):
        return False
    header.scroll_into_view_if_needed(timeout=10000)
    point = header.evaluate("""el => {
        const card = el.closest('app-bill-contract');
        if (!card) return null;
        // Diagnostic: the title is nested in four divs inside the div
        // which also owns the expanded details. Only the header branch
        // (level four) may contain the expansion control.
        let row = el;
        for (let i = 0; i < 4; i++) {
            row = row.parentElement;
            if (!row || row.tagName !== 'DIV' || row === card) return null;
        }
        if (!card.contains(row)) return null;
        const r = row.getBoundingClientRect();
        const title = el.getBoundingClientRect();
        if (r.width < 200 || r.height < 12 || r.right > innerWidth + 1) return null;
        const y = title.top + title.height / 2;
        if (y < r.top || y > r.bottom || y < 0 || y >= innerHeight) return null;
        // Prefer an actual arrow-like node; otherwise accept only a blank
        // hit target at the observed right-edge position, not a text/link
        // control such as payment or document actions.
        for (const inset of [24, 18, 30, 12, 36]) {
            const x = r.right - inset;
            const hit = document.elementFromPoint(x, y);
            if (!hit || !row.contains(hit) || hit === row || !card.contains(hit)) continue;
            const actionable = hit.closest('a,button,[role=button],input');
            if (actionable && (!row.contains(actionable) ||
                actionable.matches('a[href],input') ||
                (actionable.textContent || '').trim())) continue;
            const text = (hit.textContent || '').trim();
            if (text && !/^[\\u2303\\u2304\\u25b2\\u25bc\\u25b4\\u25be\\u2039\\u203a\\u276e\\u276f]+$/.test(text)) continue;
            return {x, y};
        }
        return null;
    }""")
    if point is None:
        return False
    page.mouse.click(point["x"], point["y"])
    return True


def wallet_structure(page):
    """Report DOM structure only; never export text, IDs, URLs or attribute values."""
    if not on_portal(page.url) or urlsplit(page.url).path.rstrip("/") != "/my-edison/e-wallet":
        return {"wallet_page": False}
    scope = wallet_history(page)
    if scope is None:
        return {"wallet_page": True, "history_found": False}
    rows = visible_texts(scope, "Bolletta")
    result = {"wallet_page": True, "history_found": True, "rows": len(rows),
              "controls": download_controls(page)}
    if not rows:
        return result
    result["first_row_ancestors"] = rows[0].evaluate("""el => {
        const out = [];
        const labels = ['Bolletta', 'Bolletta sintetica', 'Bolletta dettagliata', 'Da pagare'];
        const visible = n => !!n.getClientRects().length && getComputedStyle(n).visibility !== 'hidden';
        const exact = (n, label) => [...n.querySelectorAll('*')].filter(x =>
            x.textContent.trim() === label && ![...x.children].some(c => c.textContent.trim() === label));
        for (let n = el, level = 0; n && level < 10; n = n.parentElement, level++) {
            const counts = Object.fromEntries(labels.map(label => [label, exact(n, label).filter(visible).length]));
            if (counts['Da pagare'] || counts.Bolletta > 1) break;
            const candidates = [...n.querySelectorAll('button,[role=button],[aria-expanded],summary,[tabindex],svg')]
                .filter(visible).slice(0, 20).map(x => ({
                    tag: x.tagName.toLowerCase(),
                    role_button: x.getAttribute('role') === 'button',
                    expanded: ['true','false'].includes(x.getAttribute('aria-expanded')) ? x.getAttribute('aria-expanded') : null,
                    pointer: getComputedStyle(x).cursor === 'pointer',
                    contains_label: labels.filter(label => x.textContent.trim() === label)
                }));
            out.push({level, tag: n.tagName.toLowerCase(),
                pointer: getComputedStyle(n).cursor === 'pointer',
                counts, candidates});
        }
        return out;
    }""")
    return result


def arm_wallet_click(page, target, label):
    """Learn a structural click target from an explicit user's invoice click."""
    target.evaluate("""(el, label) => {
        if (window.__edisonClickListener) document.removeEventListener('click', window.__edisonClickListener, true);
        window.__edisonClickRecipe = null;
        const clean = node => (node.textContent || '').replace(/\\s+/g, ' ').trim();
        const card = el.closest('app-bill-contract');
        window.__edisonClickListener = event => {
            if (!event.isTrusted || !card || !(event.target instanceof Element) || !card.contains(event.target)) return;
            let root = el;
            for (let up = 0; up <= 6 && root && root !== card; up++, root = root.parentElement) {
                if (clean(root) !== label) break;
                if (!root.contains(event.target)) continue;
                let node = event.target;
                const path = [];
                while (node !== root) {
                    const parent = node.parentElement;
                    if (!parent || path.length >= 8) return;
                    path.unshift({index: Array.from(parent.children).indexOf(node), tag: node.tagName.toLowerCase()});
                    node = parent;
                }
                const rect = event.target.getBoundingClientRect();
                if (rect.width <= 0 || rect.height <= 0) return;
                window.__edisonClickRecipe = {up, root: root.tagName.toLowerCase(), path,
                    x: Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)),
                    y: Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height))};
                return;
            }
        };
        document.addEventListener('click', window.__edisonClickListener, true);
    }""", label)


def learned_wallet_click(page, target, label, recipe):
    """Replay only the validated structural target within the exact PDF label."""
    point = target.evaluate("""(el, args) => {
        const {label, recipe} = args;
        const clean = node => (node.textContent || '').replace(/\\s+/g, ' ').trim();
        const card = el.closest('app-bill-contract');
        if (!card || !Number.isInteger(recipe.up) || recipe.up < 0 || recipe.up > 6 ||
            !Array.isArray(recipe.path) || recipe.path.length > 8) return null;
        let root = el;
        for (let i = 0; i < recipe.up; i++) {
            root = root.parentElement;
            if (!root || root === card || clean(root) !== label) return null;
        }
        if (root.tagName.toLowerCase() !== recipe.root || clean(root) !== label) return null;
        let node = root;
        for (const step of recipe.path) {
            if (!Number.isInteger(step.index) || step.index < 0) return null;
            node = node.children[step.index];
            if (!node || node.tagName.toLowerCase() !== step.tag) return null;
        }
        if (!Number.isFinite(recipe.x) || !Number.isFinite(recipe.y) ||
            recipe.x < 0 || recipe.x > 1 || recipe.y < 0 || recipe.y > 1) return null;
        const link = node.closest('a[href]');
        if (link && new URL(link.href).origin !== location.origin) return null;
        const rect = node.getBoundingClientRect();
        const x = rect.left + rect.width * recipe.x, y = rect.top + rect.height * recipe.y;
        const hit = document.elementFromPoint(x, y);
        if (!hit || !node.contains(hit) || !root.contains(hit)) return null;
        return {x: rect.width * recipe.x, y: rect.height * recipe.y};
    }""", {"label": label, "recipe": recipe})
    if point is None:
        return False
    node = target
    for _ in range(recipe["up"]):
        node = node.locator("xpath=..")
    for step in recipe["path"]:
        node = node.locator(f"xpath=./*[{step['index'] + 1}]")
    # Playwright checks stability, visibility and hit testing on the actual node.
    node.click(position=point, timeout=10000)
    return True


def download_wallet_invoices(page, capture, label, details):
    """Expand each visible history invoice, then select its explicit PDF type."""
    if label not in WALLET_LABELS or not on_portal(page.url) or urlsplit(page.url).path.rstrip("/") != "/my-edison/e-wallet":
        details["reason"] = "not_wallet_page"
        return "check_layout"
    scope = wallet_history(page)
    if scope is None:
        details["reason"] = "history_not_found"
        return "check_layout"
    rows = len(visible_texts(scope, "Bolletta"))
    details.update(rows=rows, expanded=0, clicked=0)
    original_url = page.url
    for index in range(min(rows, MAX_DOWNLOADS)):
        if capture.denied or auth_required(page):
            return "auth_required"
        scope = wallet_history(page)
        if scope is None or page.url != original_url:
            details["reason"] = "history_changed"
            return "check_layout"
        headers = visible_texts(scope, "Bolletta")
        if len(headers) != rows:
            details["reason"] = "row_count_changed"
            return "check_layout"
        header = headers[index]
        target = wallet_control(header, label)
        if target is None:
            if not expand_wallet_row(page, header):
                details["reason"] = "expansion_control_not_identified"
                return "check_layout"
            details["expanded"] += 1
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if capture.denied or auth_required(page):
                    return "auth_required"
                if page.url != original_url:
                    break
                target = wallet_control(header, label)
                if target is not None:
                    break
                page.wait_for_timeout(200)
        if target is None or page.url != original_url:
            details["reason"] = "invoice_control_not_found"
            return "check_layout"
        # Visible accordion content can still be moving or disabled during expansion.
        # Wait for the transition, then let Playwright check actionability.
        page.wait_for_timeout(1500)
        if capture.denied or auth_required(page):
            return "auth_required"
        target = wallet_control(header, label)
        if target is None or page.url != original_url:
            details["reason"] = "invoice_control_changed_after_expansion"
            return "check_layout"
        target.click(trial=True, timeout=10000)
        # A text label may be nested inside a link; validate the closest link.
        href = target.evaluate("(el) => el.closest('a[href]')?.href || ''")
        if href.startswith(("http://", "https://")) and not on_portal(href):
            details["reason"] = "external_download_link"
            return "check_layout"
        before = capture.start_document_probe()
        try:
            recipe = capture.click_recipes.get(label)
            if recipe:
                details["click_method"] = "calibrated_locator"
                target.scroll_into_view_if_needed(timeout=10000)
                if not learned_wallet_click(page, target, label, recipe):
                    details["reason"] = "learned_control_changed"
                    return "check_layout"
            else:
                details["click_method"] = "text_locator"
                target.click(timeout=10000)
            details["clicked"] += 1
            deadline = time.monotonic() + 20
            while capture.pdf_count == before and time.monotonic() < deadline:
                if capture.denied or auth_required(page):
                    return "auth_required"
                page.wait_for_timeout(200)
        finally:
            details.setdefault("document_attempts", []).append(capture.finish_document_probe())
        if capture.pdf_count == before:
            details["reason"] = "no_pdf_download_event"
            return "check_layout"
    if rows > MAX_DOWNLOADS:
        details["reason"] = "download_limit_reached"
        return "partial"
    return "ok" if rows else "check_layout"


def download_invoices(page, capture, label, details=None):
    """Click only an explicitly configured read-only invoice download label."""
    if details is None:
        details = {}
    if not label:
        return "ok"
    if label in WALLET_LABELS:
        return download_wallet_invoices(page, capture, label, details)
    # No arbitrary action strings: only clearly named PDF/invoice downloads.
    if not re.fullmatch(r"(?:scarica|download)(?:\s+(?:il|la|in|della|copia))*\s+(?:bolletta|fattura|pdf)(?:\s+(?:in\s+)?pdf)?", label, re.I):
        raise ValueError("Use an explicit invoice or PDF download label")
    targets = page.get_by_role("button", name=label, exact=True).or_(
        page.get_by_role("link", name=label, exact=True))
    count = targets.count()
    details["matches"] = count
    details["visible_matches"] = sum(target.is_visible() for target in targets.all())
    details["clicked"] = 0
    if not details["visible_matches"]:
        details["reason"] = "no_visible_matching_control"
        return "check_layout"
    original_url = page.url
    for i in range(min(count, MAX_DOWNLOADS)):
        if capture.denied or auth_required(page):
            return "auth_required"
        if targets.count() != count or page.url != original_url:
            return "check_layout"
        target = targets.nth(i)
        if not target.is_visible():
            continue
        if target.get_attribute("href"):
            href = target.evaluate("(el) => el.href")
            if href.startswith(("http://", "https://")) and not on_portal(href):
                return "check_layout"
        before = capture.pdf_count
        target.click(timeout=10000)
        details["clicked"] += 1
        deadline = time.monotonic() + 15
        while capture.pdf_count == before and time.monotonic() < deadline:
            if capture.denied or auth_required(page):
                return "auth_required"
            page.wait_for_timeout(200)
        if capture.pdf_count == before:
            details["reason"] = "no_pdf_download_event"
            return "check_layout"
    return "ok"


def sync_outcomes(capture, download_label=None):
    """Report document delivery independently of opportunistic JSON capture."""
    if capture.denied or any(r["state"] == "auth_required" or
                              r.get("download_state") == "auth_required"
                              for r in capture.page_results):
        return "auth_required", "auth_required", "auth_required" if download_label else "not_requested"
    data_state = ("ok" if capture.records.get("contracts") and capture.records.get("bills")
                  and all(r["state"] == "ok" for r in capture.page_results)
                  and not capture.errors else
                  "partial" if capture.records else "check_layout")
    document_state = "not_requested"
    if download_label:
        reports = [r for r in capture.page_results if "download_state" in r]
        if (reports and all(r["download_state"] == "ok" for r in reports)
                and capture.pdf_count > 0 and not capture.errors):
            document_state = "ok"
        else:
            document_state = "partial" if capture.pdf_count else "check_layout"
    # An explicitly requested PDF sync is successful when document delivery
    # succeeds. Structured JSON remains an independent, best-effort outcome.
    overall = document_state if download_label else data_state
    return overall, data_state, document_state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["setup", "sync", "inspect-wallet", "inspect-download"])
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--inbox", type=Path, required=True)
    parser.add_argument("--executable", help="Path to installed Chrome/Chromium")
    parser.add_argument("--history", action="store_true", help="Also open the observed full payment history page during sync")
    parser.add_argument("--download-label", help="Exact accessible label of a PDF download control")
    args = parser.parse_args()
    os.umask(0o077)
    for folder in (args.profile, args.data_dir, args.inbox):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.profile.resolve() in (args.data_dir.resolve(), args.inbox.resolve()):
        parser.error("Use a separate private browser profile")
    config = args.data_dir / "pages.json"
    capture = Capture(args.inbox)
    recipe_file = args.data_dir / "download-controls.json"
    if recipe_file.is_file():
        try:
            recipes = json.loads(recipe_file.read_text())
            if isinstance(recipes, dict):
                capture.click_recipes = {key: value for key, value in recipes.items()
                                         if key in WALLET_LABELS and isinstance(value, dict)}
        except (OSError, ValueError):
            pass
    state = "error"
    data_state = "not_requested"
    document_state = "not_requested"
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            kwargs = {"headless": False, "accept_downloads": True}
            if args.executable:
                kwargs["executable_path"] = args.executable
            browser = pw.chromium.launch_persistent_context(args.profile, **kwargs)
            try:
                browser.on("response", capture.response)
                browser.on("requestfinished", capture.request_finished)
                def attach(page):
                    capture.observe_page(page)
                    page.on("download", capture.download)
                browser.on("page", attach)
                for page in browser.pages:
                    attach(page)
                page = browser.pages[0] if browser.pages else browser.new_page()
                if args.command == "inspect-download":
                    page.goto("https://www.edisonenergia.it/my-edison/e-wallet", wait_until="domcontentloaded", timeout=45000)
                    interactive_input(browser, "Espandi la prima bolletta nello storico, poi premi Invio SENZA scaricare: ")
                    if capture.denied or auth_required(page):
                        state = "auth_required"
                    else:
                        label = args.download_label or "Bolletta sintetica"
                        if label not in WALLET_LABELS:
                            raise ValueError("Choose one of the two wallet PDF labels")
                        scope = wallet_history(page)
                        headers = visible_texts(scope, "Bolletta") if scope is not None else []
                        target = wallet_control(headers[0], label) if headers else None
                        if target is not None:
                            arm_wallet_click(page, target, label)
                        before = capture.start_document_probe()
                        try:
                            interactive_input(browser, f"Clicca manualmente {label}, attendi il download, poi premi Invio: ")
                            page.wait_for_timeout(3000)
                        finally:
                            report = capture.finish_document_probe()
                        report["pdf_count"] = capture.pdf_count - before
                        recipe = page.evaluate("() => window.__edisonClickRecipe || null") if on_portal(page.url) else None
                        report["control_learned"] = bool(recipe and report["pdf_count"])
                        if report["control_learned"]:
                            capture.click_recipes[label] = recipe
                            write_json(recipe_file, capture.click_recipes)
                        write_json(args.data_dir / "download-probe.json", report)
                        print(json.dumps(report, ensure_ascii=False))
                        state = "auth_required" if capture.denied else ("ok" if report["pdf_count"] else "check_layout")
                elif args.command == "inspect-wallet":
                    page.goto("https://www.edisonenergia.it/my-edison/e-wallet", wait_until="domcontentloaded", timeout=45000)
                    interactive_input(browser, "Attendi la lista delle bollette chiuse, poi premi Invio: ")
                    page.wait_for_timeout(1000)
                    if auth_required(page) or capture.denied:
                        state = "auth_required"
                    else:
                        before = wallet_structure(page)
                        interactive_input(browser, "Espandi SOLO la prima bolletta dello Storico Pagamenti usando la freccia, senza scaricare nulla, poi premi Invio: ")
                        page.wait_for_timeout(1000)
                        if auth_required(page) or capture.denied:
                            state = "auth_required"
                        else:
                            after = wallet_structure(page)
                            report = {"before": before, "after": after}
                            write_json(args.data_dir / "wallet-layout.json", report)
                            print(json.dumps(report, ensure_ascii=False))
                            state = "ok" if before.get("history_found") and after.get("history_found") else "check_layout"
                elif args.command == "setup":
                    page.goto(HOME, wait_until="domcontentloaded", timeout=45000)
                    print("Accedi manualmente a Edison, risolvi eventuali verifiche e seleziona Ricordami.")
                    pages = []
                    while True:
                        interactive_input(browser, "Apri una sezione dati (e scarica un PDF se vuoi), poi premi Invio: ")
                        active = browser.pages[-1]
                        active.wait_for_timeout(3000)
                        if not portal_page(active.url) or auth_required(active):
                            print("Serve una pagina My Edison autenticata con un URL stabile.")
                        elif active.url not in pages:
                            pages.append(active.url)
                        else:
                            print("Stesso URL: la sezione potrebbe essere dinamica.")
                        print(json.dumps(capture.summary(), ensure_ascii=False))
                        if interactive_input(browser, "Aggiungere un'altra sezione? [s/N] ").strip().lower() != "s":
                            break
                    capture.pages_recorded = len(pages)
                    if not pages:
                        state = "check_layout"
                    else:
                        write_json(config, pages)
                        # Login may initially return 401 before the user completes it.
                        state = "ok" if capture.records or capture.pdf_count else "check_layout"
                else:
                    pages = json.loads(config.read_text())
                    if not isinstance(pages, list) or not pages or not all(
                            isinstance(url, str) and portal_page(url) for url in pages):
                        raise ValueError("Run setup with official stable My Edison pages")
                    if args.history and HISTORY_PAGE not in pages:
                        pages.append(HISTORY_PAGE)
                    capture.pages_recorded = len(pages)
                    state = "ok"
                    for index, url in enumerate(pages, 1):
                        before = {k: len(v) for k, v in capture.records.items()}
                        previous_count = sum(before.values())
                        capture.last_data_activity = time.monotonic()
                        page.goto(url, wait_until="domcontentloaded", timeout=45000)
                        page_state = wait_for_data(page, capture, previous_count)
                        # The wallet can render history without a newly classified
                        # API response (e.g. cached data). Keep the JSON state
                        # separate from whether invoice controls are available.
                        is_wallet = on_portal(page.url) and urlsplit(page.url).path.rstrip("/") == "/my-edison/e-wallet"
                        if is_wallet and page_state != "auth_required":
                            deadline = time.monotonic() + 10
                            while time.monotonic() < deadline:
                                if capture.denied or auth_required(page):
                                    page_state = "auth_required"
                                    break
                                if wallet_history(page) is not None:
                                    break
                                page.wait_for_timeout(250)
                        delta = {k: len(v) - before.get(k, 0)
                                 for k, v in capture.records.items()
                                 if len(v) > before.get(k, 0)}
                        report = {"page": index, "state": page_state, "categories": delta,
                                  "wallet_page": on_portal(page.url) and urlsplit(page.url).path.rstrip("/") == "/my-edison/e-wallet"}
                        if report["wallet_page"] and page_state != "auth_required":
                            scope = wallet_history(page)
                            report["history_rows"] = len(visible_texts(scope, "Bolletta")) if scope is not None else 0
                        capture.page_results.append(report)
                        if page_state == "auth_required":
                            state = page_state
                            break
                        # Inspect known labels without clicking anything on a bill page.
                        if delta.get("bills") and page_state == "ok":
                            report["download_controls"] = download_controls(page)
                        # Only attempt explicit invoice controls on a settled bill page.
                        if (args.download_label and page_state != "auth_required"
                                and ((args.download_label in WALLET_LABELS and is_wallet
                                      and report.get("history_rows", 0))
                                     or (args.download_label not in WALLET_LABELS
                                         and page_state == "ok" and delta.get("bills")))):
                            details = {}
                            report["download_details"] = details
                            result = download_invoices(page, capture, args.download_label, details)
                            report["download_state"] = result
                            if result == "auth_required":
                                state = result
                                break
                    state, data_state, document_state = sync_outcomes(capture, args.download_label)
            finally:
                browser.close()
    except KeyboardInterrupt:
        state = "interrupted"
    except Exception as exc:
        # Never log exception messages containing URLs, identifiers or credentials.
        print("Edison connector:", type(exc).__name__)
        state = "error"
    if capture.records and args.command not in ("inspect-wallet", "inspect-download"):
        complete_data = data_state == "ok" if args.command == "sync" else state == "ok"
        filename = "last-capture.json" if complete_data else "partial-capture.json"
        write_json(args.data_dir / filename, capture.records)
    status = {"state": state, "checked": time.time(), **capture.summary()}
    if args.command == "sync":
        if state in ("error", "interrupted"):
            data_state = state
            if args.download_label:
                document_state = state
        status.update(data_state=data_state, document_state=document_state)
    write_json(args.data_dir / "portal-status.json", status)
    print(json.dumps(status, ensure_ascii=False))
    return 0 if state == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
