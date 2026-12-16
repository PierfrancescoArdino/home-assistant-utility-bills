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


## Experimental native HTTP client (OAuth)

The public PingOne OIDC discovery document confirms server-level support for
authorization code with S256 PKCE, device authorization and refresh tokens.
This is not evidence that Edison enables these grants for third-party clients
or exposes a billing resource to them. The portal's own login includes
reCAPTCHA; its credentials, client registration and browser tokens are not
used by this prototype.

Install the native client dependency and inspect public metadata:

```bash
python -m pip install aiohttp
python tools/edison_http.py discover
python -m pytest -q tests/test_edison_oauth.py
```

The following commands require an independently registered public client
authorized by Edison for this integration. Set CLIENT_ID and SCOPES to the
values supplied by Edison; do not use the first-party portal client ID.
Device flow requires device authorization to be enabled for that client.
PKCE requires the registered redirect URI
`http://127.0.0.1:8765/callback` (or the configured callback port).
Complete the official login in your ordinary browser; never supply tokens
or passwords to the CLI.

```bash
python tools/edison_http.py device-login --client-id "$CLIENT_ID" --scopes "$SCOPES"
# Alternative, using the registered loopback redirect:
python tools/edison_http.py pkce-login --client-id "$CLIENT_ID" --scopes "$SCOPES"
python tools/edison_http.py check --client-id "$CLIENT_ID" --scopes "$SCOPES"
python tools/edison_http.py refresh --client-id "$CLIENT_ID" --scopes "$SCOPES"
```

Use only one login method for a given local state directory. Token rotation is
persisted atomically in `~/.local/share/edison/oauth/tokens.json` with private
permissions, serialized across CLI invocations. This file must never be
uploaded or committed. Refresh failures stop the operation. The check command
verifies UserInfo only, not billing access.

Once Edison supplies authorized read-only resource URLs and a billing API
scope, structured acquisition can be tested using:

```bash
python tools/edison_http.py sync --client-id "$CLIENT_ID" --scopes "$SCOPES" \
  --resource-scope "$BILLING_SCOPE" \
  --resource-url "$CONTRACTS_URL" --resource-url "$BILLS_URL"
```

Resource URLs must be explicitly authorized HTTPS URLs on www.edisonenergia.it.
The client rejects identity-only scopes, never follows redirects and uses the
verified contract/invoice list projection. The HTTP output is separate from the
working browser worker: `~/.local/share/edison/http-data`. Native PDF download,
consumption endpoints and a Home Assistant config flow are not implemented:
the necessary resource contracts are not yet verified. No native credentials
or tokens from the official browser have been imported.


### Observed first-party refresh behavior

A successful refresh in the ordinary My Edison browser was observed through
the same-origin proxy `POST /ping/as/token`, with form-encoded
`grant_type=refresh_token`, `client_id` and `refresh_token` fields.
The response contained `access_token`, `token_type=Bearer`,
`expires_in=3600`, a replacement `refresh_token`, `scope` and
`id_token`. This confirms issuance of a replacement refresh token, not
whether the previous refresh token is immediately invalidated.

The observed browser request also included session cookies. Neither
cookie independence nor permission for an independent client to use this
proxy has been established. The prototype continues to use the standard
discovered token endpoint with an independently authorized registration.
No first-party client ID, token, cookie, identity claim or password from
the observation is stored in this repository. The existing token rotation
logic already accepts this response schema for authorized clients.


### History page coverage

The regular browser sync can optionally visit the observed full payment history
view, without changing the saved setup or triggering payment actions:

```bash
python tools/edison.py sync --history \
  --profile ~/.local/share/edison/browser \
  --data-dir ~/.local/share/edison/data \
  --inbox ~/.local/share/edison/inbox
```

The status report counts supply/date-range combinations for which all page
indices and expected row counts reported by the portal were observed.
Repeated responses do not increase page coverage. It is not proof of complete
account history, nor invoice reconciliation. This option visits the history
view but does not yet operate pagination or supply selection controls.
The default sync and PDF delivery behavior is unchanged.


### Native HTTP history (offline-tested prototype)

For an independently authorized client and explicitly authorized resource URLs,
the `history` command obtains the account's contract list, selects active
supplies by default, and requests invoice pages for each selected supply.

```bash
python tools/edison_http.py history --client-id "$CLIENT_ID" --scopes "$SCOPES" \
  --resource-scope "$BILLING_SCOPE" --contracts-url "$CONTRACTS_URL" \
  --history-base "$HISTORY_BASE" --start 2025-01-01 --end 2026-01-01
```

The authorized history base must match the observed contract-specific history
route, without a contract identifier or query parameters. `--include-inactive`
adds ceased and other non-active supplies; `--page-size` defaults to 12 and
`--max-pages` defaults to 50 total invoice-page requests (maximum 100).
Unexpected or repeated pages, changing totals and missing contract provenance
prevent promotion of a partial snapshot to the last complete snapshot.
A successful snapshot covers the selected supplies and requested dates only.
HTTP errors stop the operation. Tests use synthetic responses and do not contact
Edison; real HTTP history authorization and PDF delivery remain unverified.


### Native HTTP PDF delivery diagnostic

Live owner-operated tests confirmed bearer-only access to the contract list,
recent bills, a complete first history page, and one synthetic PDF. Three
manually observed download IDs matched the invoice number after removing
leading zeroes. This is empirical evidence for the tested supply, not a
provider-wide API guarantee.

```bash
python tools/edison_download.py --start 2024-12-16 --end 2026-12-16
python tools/edison_download.py --start 2024-12-16 --end 2026-12-16 --download
```

The first command reports the document plan without downloading. Both ask
for the account owner's valid access token interactively; the token is not
saved. The second saves original synthetic PDFs in the private
`~/.local/share/edison/http-inbox` directory. Only active supplies and a
complete first history page per supply are currently supported. The default
limit is 12 documents (maximum 24); incomplete history, ambiguous identifiers
and rejected requests stop delivery. The digest filename is transport-only,
not invoice reconciliation. No cookies, refresh attempts, or redirects are used.
Independent HTTP renewal remains unverified after an invalid_grant response.


### Authorized OAuth session lifecycle

The independently authorized OAuth client renews an expiring access token
within 60 seconds of expiry and atomically saves the replacement token record.
A terminal authorization refusal (including invalid_grant) replaces that
record with a credential-free reauthorization marker. Subsequent access
attempts stop locally without sending another refresh request. An explicit
device-login or pkce-login for the same registered client can then create
a new grant. Transient errors preserve the grant and are reported, without
an automatic retry inside the current operation.

These lifecycle tests are synthetic; they do not establish that the portal's
first-party browser grant supports independent HTTP renewal. The owner-operated
HTTP downloader remains a separate, manually authorized access-token diagnostic.

Concurrent access calls on the same OAuthClient instance and state file share
one in-flight renewal task. Both success and failure are shared; cancellation
of an individual waiter does not cancel token rotation. This is per-client,
per-event-loop coordination, not cross-process locking. The CLI continues to
serialize separate invocations with its existing file lock. Use one client
instance per account in a future integration.


### PingOne refresh policy research (2026-12-16)

The observed My Edison refresh rotates the refresh token and retains the
session identifier. Its nominal refresh-token expiry did not advance in the
latest observation. The response sets infrastructure cookies; this does not
establish whether cookies are required by the token endpoint.

PingOne documents configurable refresh-token lifetime, rolling duration,
reuse grace period and replay protection. Reuse of a rotated token can
invalidate its descendants. By default, refresh validity also depends on the
server-side user session, even before nominal token expiry. These mechanisms
are consistent with observations but do not establish the cause of the
earlier invalid_grant or the actual Edison tenant configuration.

References:
- https://docs.pingidentity.com/pingone/applications/p1_refresh_token_rotation.html
- https://docs.pingidentity.com/pingone/applications/p1_edit_application_singlepage.html
- https://developer.pingidentity.com/pingone-api/foundations/authentication-concepts/access-tokens-and-id-tokens/token-validation.html
- https://docs.pingidentity.com/pingone/applications/p1_grant_types.html
- https://developer.pingidentity.com/pingone-api/platform/application-management.html

Device authorization and authorization code with PKCE are supported by
PingOne, subject to client registration, enabled grant types and resource
permissions. The previously observed discovery document did not advertise
dynamic client registration. No public My Edison third-party registration
process was identified. Discovery alone does not grant billing access.

PingOne announces that JWT refresh tokens will be deprecated beginning
March 2, 2027, in favor of opaque refresh tokens:
https://docs.pingidentity.com/pingone/applications/p1_refresh_tokens.html
The existing authorized OAuth client treats refresh tokens as opaque strings
and uses expires_in for access-token scheduling; do not make decoding
refresh-token claims a runtime requirement.

No further refresh requests using the refused browser grant are planned.
The existing owner-operated HTTP acquisition diagnostic remains separate
from the independently authorized OAuth implementation. Browser acquisition
with manual sign-in and the existing invoice intake mechanisms remain
available alternatives.
