# Architecture and extension points

## The register

Home Assistant hosts the private ledger and original PDFs. Every input goes through reconciliation and starts in review. Each supply has a stable ID and can serve multiple properties. Source availability and Drive availability are independent of approval and accounting.

| Module | Responsibility |
| --- | --- |
| `intake.py`, `mailbox.py` | Read a configured source, decode a document and recover an original for manual review. |
| `parsers.py` | Interpret a recognized layout and extract identifiers with no account access. |
| `registry.py`, `supplies.py` | Track source cursors and identity, associate contracts with supplies and maintain property metadata. |
| `allocations.py`, `sharing.py` | Validate effective-dated shares, freeze a cent-exact allocation and project legacy snapshots. |
| `ledger.py`, `management.py`, `metrics.py` | Apply review decisions, record dated payments and calculate approved and pending totals. |
| `drive.py`, `exporter.py` | Select a destination and upload or move one persistent remote original. |
| `coordinator.py`, `api.py` | Persist changes, schedule I/O, expose administrator actions and publish HA entities. |

## Add a document source

For a supplier that provides invoice files, the smallest adapter is an external process that writes completed PDFs into the configured inbox. MyAQP is an example of a worker with its own authenticated browser profile. A native adapter can instead register a `SourceAdapter` in `intake.SOURCES`, expose its configuration in the options flow, and return source-local identifiers and raw documents. A source may supply structured invoice data directly. Keep vendor authentication, navigation and cursors in the adapter. Keep allocation and payments in the register.

A new PDF reader belongs in `PDF_PARSERS`. It returns provider, utility, invoice number, issue and due dates, billing period and signed integer cents. Include the exact contract ID and a distinct payable amount when the layout supplies them. Check for conflicting dates or amounts and send ambiguous originals to manual review. Cover each supported document layout with a synthetic or redacted fixture.

## Further work

MyAQP needs authenticated validation of its invoice list, download controls and pagination on real accounts. Additional supplier portals and standalone WindTre/Edison PDF layouts can be added independently when representative documents or documented APIs are available. Meter-reading-based apportionment, lease periods and automatic notifications remain possible extensions.
