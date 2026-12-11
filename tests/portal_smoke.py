"""Exercise browser and HTTP downloads from a loopback-only synthetic invoice portal."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
from pathlib import Path
import shutil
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
def local_portal(pdf):
    served = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            served.append(self.path)
            self.send_response(200)
            if self.path in ("/documento/12345", "/originale"):
                body = pdf
                self.send_header("Content-Type", "application/pdf")
                if self.path == "/documento/12345":
                    self.send_header("Content-Disposition", 'attachment; filename="bolletta.pdf"')
            else:
                body = LIST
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


if __name__ == "__main__":
    smoke()
