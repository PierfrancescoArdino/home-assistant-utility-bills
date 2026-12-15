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
Live validation: the persistent desktop profile fetched contracts and invoice JSON on
some runs, and successfully downloaded all five visible historical synthetic PDF
invoices in one unattended run. JSON capture is intermittent; complete historical
coverage and long-term session durability are not yet established.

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

For the observed Edison wallet, calibrate the exact invoice control once using
the same browser profile:

```bash
python tools/edison.py inspect-download \
  --profile ~/.local/share/edison/browser \
  --data-dir ~/.local/share/edison/data \
  --inbox ~/.local/share/edison/inbox
```

Open the first historical invoice manually, press Enter, click Bolletta sintetica,
and press Enter after the original PDF downloads. Confirm `control_learned: true`.
Then request document delivery:

```bash
python tools/edison.py sync \
  --profile ~/.local/share/edison/browser \
  --data-dir ~/.local/share/edison/data \
  --inbox ~/.local/share/edison/inbox \
  --download-label "Bolletta sintetica"
```

The optional detailed PDF label is not live-validated; calibrate it separately
with `inspect-download --download-label "Bolletta dettagliata"` and use a separate
document destination if needed. The worker processes visible historical invoices
only, not pending payments, and has a bounded per-page download limit.
No arbitrary POST requests are replayed. A changed layout, login challenge,
or failed download stops document delivery. There is no auto-login,
CAPTCHA bypass, credential extraction or stealth browser configuration.

For sync, `data_state` reports structured JSON acquisition and `document_state`
reports original PDF delivery. When a download label is supplied, the overall
state and exit code reflect document delivery; otherwise they reflect JSON
acquisition. Authentication failures always take precedence. Incomplete JSON
snapshots never replace the last complete snapshot.

## Local output

- `data/portal-status.json`: safe diagnostic counts and status; share this
  if troubleshooting.
- `data/last-capture.json`: private JSON payloads for matching GET requests,
  not a normalized API contract. Keep local; may include addresses, customer
  IDs, billing and consumption data.
- `data/partial-capture.json`: private incomplete JSON capture, if any.
- `data/download-controls.json`: private structural calibration for explicit PDF controls.
- `data/pages.json`: private stable portal pages.
- `inbox/edison-*.pdf`: original invoice PDF downloads. Move the PDFs into
  the existing Utility Bills inbox once verified.

The browser profile contains authentication state and must remain private.
Use private directories on a trusted machine. The worker is deliberately
visible and requires a graphical desktop. Home Assistant OS deployment,
automated refresh, full consumption/reading coverage, detailed PDFs and
unattended operation over longer periods are not yet verified.

## Validation

`python -m pytest -q tests/test_edison_portal.py` tests the URL policy,
capture scope, credential-key filtering, PDF handling and denied responses
using synthetic data. Live testing is necessary before deployment.


## Structured data discovery

The verified contract model can be exercised offline with
`python tools/edison_models.py --data-dir ~/.local/share/edison/data`.
It recognizes the observed `contratti` list and reports only counts.

To investigate invoice response schemas without collecting additional raw
payloads, run:

```bash
python tools/edison_discovery.py \
  --profile ~/.local/share/edison/browser \
  --data-dir ~/.local/share/edison/data
```

Open the normal wallet views, select available supplies, and expand a historical
invoice manually. Do not initiate payments or downloads. Stop on any security
challenge. The diagnostic observes completed same-origin JSON GET requests
and reports bounded array shapes using fixed schema vocabulary. Unknown keys
are collapsed; no field values, request paths, credentials, or raw response
bodies are written to the diagnostic. Candidate shapes are hypotheses, not a
verified invoice API contract. The report is `data/data-discovery.json`.

A supported native authentication and refresh mechanism is still unverified.
The discovery tool does not implement native HTTP authentication or replay
portal requests.
