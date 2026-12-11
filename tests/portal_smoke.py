"""Exercise MyAQP browser interactions with a synthetic local fixture and no account."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright

spec = spec_from_file_location("myaqp", Path(__file__).resolve().parents[1] / "tools/myaqp.py")
portal = module_from_spec(spec)
spec.loader.exec_module(portal)

LIST = """<html lang="it"><body>
<a href="https://elsewhere.invalid/fattura-1234.pdf">Scarica fattura</a>
<a href="/privacy.pdf">Informativa privacy</a>
<a href="/documento/12345" download="bolletta.pdf" aria-label="Scarica fattura">PDF</a>
</body></html>"""


def smoke():
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        directory = Path(tmp)
        browser = pw.chromium.launch(executable_path=shutil.which("google-chrome") or shutil.which("chromium"))
        try:
            page = browser.new_page(accept_downloads=True)
            def serve(route):
                if route.request.url.endswith("/documento/12345"):
                    route.fulfill(body=b"%PDF-1.6 test", content_type="application/pdf",
                                  headers={"Content-Disposition": 'attachment; filename="bolletta.pdf"'})
                else:
                    route.fulfill(body=LIST, content_type="text/html")
            page.route("https://my.aqp.it/**", serve)
            page.goto("https://my.aqp.it/fatture")
            assert portal.capture(page, directory) == "ok"
            assert portal.capture(page, directory) == "ok"
            files = list(directory.glob("*.pdf"))
            assert len(files) == 1 and files[0].read_bytes() == b"%PDF-1.6 test"
            page.set_content('<a href="/privacy.pdf">Informativa</a>')
            assert portal.capture(page, directory) == "check_layout"
            page.set_content('<p>Nessuna fattura disponibile</p>')
            assert portal.capture(page, directory) == "ok"
            page.set_content('<input type="password">')
            assert portal.capture(page, directory) == "auth_required"
        finally:
            browser.close()
    print("MyAQP browser download, duplicate, empty list, changed layout and login states passed.")


if __name__ == "__main__":
    smoke()
