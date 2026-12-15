# Edison portal connector (experimental)

The connector is a separate, read-only desktop worker, not a released Home Assistant integration.
It does not implement invoice matching, accounting, splitting or tenant logic.
Utility Bills can ingest the original PDFs via its existing PDF inbox.

## Current evidence

The user-provided sanitized HAR shows a JSON login request, authenticated GET
responses for contracts and an invoice list, and a candidate PDF request.
The exact authentication fields, document schema and refresh API are not verified.
The user's ordinary browser retains authentication after selecting "Remember me".
No official third-party API has been confirmed.

## Initial setup on a trusted desktop

Use Python 3 and Playwright, then open a regular, visible browser with a new,
dedicated profile. Do not copy cookies from another browser, or send HAR files,
passwords, tokens, cookies or the private profile to GitHub.

```bash
python -m venv ~/.venvs/edison
source ~/.venvs/edison/bin/activate
pip install playwright
python -m playwright install chromium
python tools/edison.py setup \
  --profile ~/.local/share/edison/browser \
  --data-dir ~/.local/share/edison/data \
  --inbox ~/.local/share/edison/inbox
```

With an installed Chrome/Chromium, use e.g. `--executable /usr/bin/chromium`
instead of installing the bundled browser.

Complete the login and CAPTCHA manually, select "Remember me", open the
invoice list and download one original PDF via the portal. Repeat for
contracts, consumption or readings if their pages have distinct stable URLs.
The setup records only same-origin My Edison page URLs without query strings
or fragments. If a browser security check blocks access, stop; use the ordinary
portal and the PDF inbox instead.

Then repeat in the same profile:

```bash
python tools/edison.py sync \
  --profile ~/.local/share/edison/browser \
  --data-dir ~/.local/share/edison/data \
  --inbox ~/.local/share/edison/inbox
```

The optional `--download-label "Scarica bolletta"` (replace with the exact
visible accessible name on the portal) enables explicit PDF download controls
on the invoice page. No arbitrary POST requests are replayed. A changed layout,
login challenge, or failed download stops the run. There is no auto-login,
CAPTCHA bypass, credential extraction or stealth browser configuration.

## Local output

- `data/portal-status.json`: safe diagnostic counts and status; share this
  if troubleshooting.
- `data/last-capture.json`: private JSON payloads for matching GET requests,
  not a normalized API contract. Keep local; may include addresses, customer
  IDs, billing and consumption data.
- `data/pages.json`: private stable portal pages.
- `inbox/edison-*.pdf`: original invoice PDF downloads. Move the PDFs into
  the existing Utility Bills inbox once verified.

The browser profile contains authentication state and must remain private.
Use private directories on a trusted machine. The worker is deliberately
visible and requires a graphical desktop. Home Assistant OS deployment,
automated refresh, full consumption/reading coverage, and the actual
Edison PDF control are not yet verified.

## Validation

`python -m pytest -q tests/test_edison_portal.py` tests the URL policy,
capture scope, credential-key filtering, PDF handling and denied responses
using synthetic data. Live testing is necessary before deployment.
