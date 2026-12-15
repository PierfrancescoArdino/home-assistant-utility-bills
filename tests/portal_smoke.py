"""Exercise browser and HTTP downloads from a loopback-only synthetic invoice portal."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
from pathlib import Path
import shutil
import time
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from pypdf import PdfWriter

spec = spec_from_file_location("myaqp", Path(__file__).resolve().parents[1] / "tools/myaqp.py")
portal = module_from_spec(spec)
spec.loader.exec_module(portal)

LIST = b"""<html><body>
<a href="https://elsewhere.invalid/fattura-1234.pdf">Scarica fattura</a>
<a href="/privacy.pdf">Informativa privacy</a>
<a href="/documento/12345" download="bolletta.pdf" aria-label="Scarica fattura">PDF</a>
<button aria-label="Visualizza bolletta" onclick="fetch('/originale')">Apri</button>
</body></html>"""


@contextmanager
def local_portal(pdf, listing=LIST):
    served = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            served.append(self.path)
            self.send_response(200)
            if self.path in ("/documento/12345", "/originale") or self.path.startswith("/invoice/"):
                body = pdf
                self.send_header("Content-Type", "application/pdf")
                if self.path == "/documento/12345" or self.path.startswith("/invoice/"):
                    self.send_header("Content-Disposition", 'attachment; filename="bolletta.pdf"')
            else:
                body = listing
                self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", served
        finally:
            server.shutdown()
            thread.join()


def smoke():
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    output = BytesIO()
    writer.write(output)
    pdf = output.getvalue()
    assert portal.on_portal("https://my.aqp.it/fatture")
    assert not portal.on_portal("https://elsewhere.invalid/fatture")
    with local_portal(pdf) as (origin, served), TemporaryDirectory() as tmp, sync_playwright() as pw:
        directory = Path(tmp)
        browser = pw.chromium.launch(executable_path=shutil.which("google-chrome") or shutil.which("chromium"))
        try:
            page = browser.new_page(accept_downloads=True)
            page.goto(origin + "/fatture")
            with patch.object(portal, "on_portal", lambda url: urlsplit(url).netloc == urlsplit(origin).netloc):
                assert portal.capture(page, directory) == "ok"
                assert portal.capture(page, directory) == "ok"
                files = list(directory.glob("*.pdf"))
                assert len(files) == 1 and files[0].read_bytes() == pdf
                assert served.count("/originale") == 2 and served.count("/documento/12345") == 2
                assert "/privacy.pdf" not in served
                page.set_content('<a href="/privacy.pdf">Informativa</a>')
                assert portal.capture(page, directory) == "check_layout"
                page.set_content('<p>Nessuna fattura disponibile</p>')
                assert portal.capture(page, directory) == "ok"
                page.set_content('<input type="password">')
                assert portal.capture(page, directory) == "auth_required"
        finally:
            browser.close()
    print("MyAQP explicit and inline PDF downloads, duplicate, empty list, changed layout and login states passed.")



def edison_smoke():
    spec = spec_from_file_location("edison", Path(__file__).resolve().parents[1] / "tools/edison.py")
    edison = module_from_spec(spec)
    spec.loader.exec_module(edison)
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    output = BytesIO()
    writer.write(output)
    pdf = output.getvalue()
    html = """<html><body>
    <section><h2>Da pagare</h2><button>Bolletta</button>
    <button onclick="throw Error('must not click')">Bolletta sintetica</button></section>
    <section><h2>Storico Pagamenti</h2>
      <article><button onclick="this.nextElementSibling.hidden = !this.nextElementSibling.hidden">Bolletta</button>
        <div><a href="/invoice/1" download="one.pdf">Bolletta sintetica</a>
        <a href="/invoice/detail/1" download="detail.pdf">Bolletta dettagliata</a></div></article>
      <app-bill-contract style="display:block">
        <div>
          <div style="display:flex;align-items:center;justify-content:space-between;height:64px">
            <div><div><div><a>Bolletta</a></div></div></div>
            <i style="display:block;width:48px;height:40px"
               onclick="this.parentElement.nextElementSibling.hidden = !this.parentElement.nextElementSibling.hidden"></i>
          </div>
          <div hidden><a href="/invoice/2" download="two.pdf">Bolletta sintetica</a>
            <a href="/invoice/detail/2" download="detail.pdf">Bolletta dettagliata</a></div>
        </div>
      </app-bill-contract>
    </section></body></html>"""
    with local_portal(pdf, html.encode()) as (origin, served), TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("google-chrome") or shutil.which("chromium"))
        try:
            page = browser.new_page(accept_downloads=True)
            page.goto(origin + "/my-edison/e-wallet")
            capture = edison.Capture(Path(tmp))
            page.on("download", capture.download)
            with patch.object(edison, "on_portal", lambda url: urlsplit(url).netloc == urlsplit(origin).netloc):
                details = {}
                assert edison.download_invoices(page, capture, "Bolletta sintetica", details) == "ok", details
                assert details["rows"] == 2 and details["expanded"] == 1
                assert capture.pdf_count == 2
                assert [p for p in served if p.startswith("/invoice/")] == ["/invoice/1", "/invoice/2"]
                assert edison.download_invoices(page, capture, "Bolletta dettagliata") == "ok"
                assert [p for p in served if p.startswith("/invoice/")][-2:] == ["/invoice/detail/1", "/invoice/detail/2"]
                assert capture.pdf_count == 4
                # Exercise the calibrated control on the custom invoice card.
                scope = edison.wallet_history(page)
                header = edison.visible_texts(scope, "Bolletta")[1]
                target = edison.wallet_control(header, "Bolletta sintetica")
                edison.arm_wallet_click(page, target, "Bolletta sintetica")
                target.click()
                deadline = time.monotonic() + 10
                while capture.pdf_count < 5 and time.monotonic() < deadline:
                    page.wait_for_timeout(200)
                recipe = page.evaluate("() => window.__edisonClickRecipe")
                assert recipe and capture.pdf_count == 5
                assert edison.learned_wallet_click(page, target, "Bolletta sintetica", recipe)
                deadline = time.monotonic() + 10
                while capture.pdf_count < 6 and time.monotonic() < deadline:
                    page.wait_for_timeout(200)
                assert capture.pdf_count == 6
        finally:
            browser.close()
    print("Edison payment-history accordion and both invoice PDF types passed.")


if __name__ == "__main__":
    smoke()
    edison_smoke()
