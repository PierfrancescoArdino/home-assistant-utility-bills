"""Fetch invoice originals through the user's signed-in MyAQP browser session."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urlparse, unquote

PORTAL = "https://my.aqp.it/"
DOWNLOAD = re.compile(r"^(?:scarica|download|visualizza)(?:\s+(?:il|la|in|copia|pdf|della))*\s+(?:fattura|bolletta)(?:\s+pdf)?$", re.I)


def profile_path(value):
    """Expand a quoted tilde before Playwright resolves relative paths."""
    path = Path(value).expanduser()
    if not path.is_absolute() and Path(value).parts[:1] == ("~",):
        raise argparse.ArgumentTypeError("HOME non assoluta. Specifica un percorso assoluto.")
    return path.absolute()


def on_portal(url):
    parsed = urlparse(url)
    return parsed.scheme == "https" and parsed.hostname in {"my.aqp.it", "www.my.aqp.it"} and not parsed.username and parsed.port in (None, 443)


def atomic(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def save_pdf(directory, content):
    if not content.startswith(b"%PDF-") or len(content) > 15_000_000:
        raise ValueError("Invalid invoice PDF")
    target = directory / (hashlib.sha256(content).hexdigest()+".pdf")
    if target.exists():
        return False
    atomic(target, content)
    return True


def click_invoice(page, target, directory):
    """Accept an explicit download or an invoice returned inline by the portal."""
    downloads, responses = [], []
    def receive(response):
        if on_portal(response.url) and response.headers.get("content-type", "").split(";")[0].strip().lower() == "application/pdf":
            responses.append(response)

    on_download = downloads.append
    page.on("download", on_download)
    page.context.on("response", receive)
    original_url = page.url
    original_pages = set(page.context.pages)
    try:
        target.click(timeout=10000)
        deadline = time.monotonic() + 15
        while not downloads and time.monotonic() < deadline:
            if responses and "attachment" not in responses[0].headers.get("content-disposition", "").lower():
                break
            page.wait_for_timeout(100)
        if downloads and downloads[0].failure() is None:
            download = downloads[0]
            path = download.path()
            if not path or path.stat().st_size > 15_000_000:
                return "error"
            save_pdf(directory, path.read_bytes())
            download.delete()
        elif responses:
            response = responses[0]
            if not response.ok or int(response.headers.get("content-length", "0")) > 15_000_000:
                return "error"
            save_pdf(directory, response.body())
        else:
            return "auth_required" if page.locator("input[type=password]:visible").count() else "check_layout"
        return "ok"
    finally:
        page.remove_listener("download", on_download)
        page.context.remove_listener("response", receive)
        for popup in set(page.context.pages) - original_pages:
            popup.close()
        if page.url != original_url and on_portal(original_url):
            page.goto(original_url, wait_until="domcontentloaded", timeout=30000)


def capture(page, directory, known=None):
    """Only explicit invoice downloads and same-site PDF links are eligible."""
    if not on_portal(page.url) or page.locator("input[type=password]:visible").count():
        return "auth_required"
    known = known if known is not None else set()
    targets = page.locator("a[href],button,[role=button]")
    matched = 0
    for target in targets.all():
        if not target.is_visible():
            continue
        label = " ".join((target.get_attribute("aria-label") or target.get_attribute("title")
                          or target.inner_text()).split())
        link = target.evaluate("(el) => el.tagName === 'A' ? el.href : ''")
        if link.startswith(("http://", "https://")) and not on_portal(link):
            continue
        path = unquote(urlparse(link).path)
        direct = bool(link and on_portal(link) and path.lower().endswith(".pdf"))
        invoice_name = re.search(r'(?:fattur[ae]|bollett[ae]|invoice)', Path(path).stem, re.I)
        if not DOWNLOAD.fullmatch(label) and not (direct and invoice_name):
            continue
        matched += 1
        # A numbered, per-invoice URL is a stable cursor. Generic download buttons
        # and links are checked again, then deduplicated by actual PDF contents.
        stable_id = None
        if direct and invoice_name and re.search(r'\d{4,}', Path(path).stem):
            stable_id = hashlib.sha256((page.url + "|" + path).encode()).hexdigest()
            if stable_id in known:
                continue
        download_link = link and on_portal(link) and target.get_attribute("download") is not None
        if direct or download_link:
            response = page.context.request.get(link, max_redirects=0, timeout=30000)
            try:
                if response.status in (301,302,303,307,308,401,403):
                    return "auth_required"
                if not response.ok:
                    return "error"
                if int(response.headers.get("content-length", "0")) > 15_000_000:
                    return "error"
                save_pdf(directory, response.body())
                if stable_id:
                    known.add(stable_id)
            finally:
                response.dispose()
        else:
            state = click_invoice(page, target, directory)
            if state != "ok":
                return state
    if matched or page.get_by_text(re.compile(r"nessuna (?:fattura|bolletta)",re.I)).count():
        return "ok"
    return "check_layout"


def portal_page(browser):
    """Reuse an existing portal tab, leaving unrelated restored tabs alone."""
    for page in browser.pages:
        if on_portal(page.url):
            return page
    for page in browser.pages:
        if page.url in ("about:blank", "chrome://newtab/"):
            return page
    return browser.new_page()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["setup","sync"])
    parser.add_argument("--profile", required=True, type=profile_path)
    parser.add_argument("--chromium", help="Browser executable for setup and sync")
    parser.add_argument("--inbox", required=True, type=Path)
    parser.add_argument("--interval", type=int, default=0, help="Minutes between checks (0 runs once)")
    args=parser.parse_args()
    if args.interval < 0:
        parser.error("Use a nonnegative interval")
    os.umask(0o077)
    args.profile.mkdir(parents=True,exist_ok=True)
    args.inbox.mkdir(parents=True,exist_ok=True)
    config=args.profile/"invoice-pages.json"
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        if args.command=="setup":
            browser=pw.chromium.launch_persistent_context(args.profile/"browser",executable_path=args.chromium,headless=False)
            try:
                page=portal_page(browser)
                page.goto(PORTAL)
                page.bring_to_front()
                pages=[]
                while True:
                    input("Accedi, apri in questa scheda la lista fatture di un contratto e premi Invio: ")
                    active=page
                    if not on_portal(active.url) or active.locator("input[type=password]:visible").count():
                        print("Apri una pagina fatture del portale dopo aver effettuato l’accesso.")
                        continue
                    if active.url not in pages:
                        pages.append(active.url)
                    if input("Aggiungere un'altra pagina? [s/N] ").strip().lower()!="s":
                        break
                atomic(config,json.dumps(pages).encode())
            finally:
                browser.close()
            return 0
        pages=json.loads(config.read_text())
        if not pages or not all(on_portal(url) for url in pages):
            raise ValueError("Run setup with official MyAQP invoice pages")
        cursor = args.profile / "downloaded-invoices.json"
        known = set(json.loads(cursor.read_text())) if cursor.is_file() else set()
        while True:
            state="error"
            try:
                browser=pw.chromium.launch_persistent_context(args.profile/"browser",executable_path=args.chromium,headless=True)
                try:
                    page=portal_page(browser)
                    for url in pages:
                        page.goto(url,wait_until="domcontentloaded",timeout=45000)
                        page.locator("a[href],button,input").first.wait_for(timeout=15000)
                        state=capture(page,args.inbox,known)
                        atomic(cursor, json.dumps(sorted(known)).encode())
                        if state!="ok":
                            break
                finally:
                    browser.close()
            except Exception:
                state="error"
            atomic(args.inbox/"portal-status.json",json.dumps({"state":state,"checked":time.time()}).encode())
            print("MyAQP",state,flush=True)
            if not args.interval:
                return 0 if state=="ok" else 1
            time.sleep(args.interval*60)


if __name__=="__main__":
    raise SystemExit(main())
