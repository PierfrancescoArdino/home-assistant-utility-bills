# Utility Bills for Home Assistant

Development version (0.3.3): import utility invoices from a dedicated Gmail label, archive the original PDFs locally and calculate each tenant's share and reimbursements in integer cents. No AI or external invoice processing service is used.

## Status

- WindTre electricity/gas: email body and one PDF attachment, amount, dates, usage and reading type.
- Acquedotto Pugliese (AQP): first PDF page, amount, invoice number, issue and due dates, billing period and adjustment type. Overlapping periods caused by adjustments are allowed; identity is provider + utility + invoice number.
- Edison: not yet supported; unsupported emails are recorded as import errors, never converted into amounts.
- Local archive and review/reimbursement actions; six summary sensors. All imported invoices begin in `review`, not as outstanding debt. A bundled interactive dashboard card and multiple properties are supported; automatic notifications remain planned. The Configure menu now separates import settings from a dynamic supply registry. Existing invoice shares remain unchanged.
- Tested with synthetic fixtures and compile checks; historical WindTre and AQP imports, options reload and review totals have also been smoke-tested on a live Home Assistant instance. Full end-to-end testing remains in progress.

[Guida completa in italiano: Gmail, installazione, collaudo e rollback](docs/setup-it.md)

## Prepare Gmail

1. Enable 2-step verification and create an app password at https://myaccount.google.com/apppasswords. Enter the password only in Home Assistant, not in GitHub or chat.
2. Create an ASCII Gmail label, e.g. `Bollette`. Apply it **only** to the correct property and contracts. In Gmail, create filters using the exact verified supplier senders and invoice subjects plus contract/address constraints where possible. WindTre subjects start with `La tua bolletta Luce:` or `La tua bolletta Gas:`; AQP subjects start with `MyAQP - Fattura Online` or `AQP Facile - Fattura Online`. Do not label OTPs, promotional emails, reminders or unrelated supplies. Apply filters to relevant historical conversations as needed. Edison invoices can be labeled after the parser is available.
3. Choose a start date appropriate to the tenant's occupancy. The date filters received email, not invoice period. Review bills that overlap occupancy dates manually.

Each source selects only its configured folder, uses TLS IMAP, and uses `BODY.PEEK[]` and read-only mailbox access so no messages are marked read, moved, deleted or sent. Gmail app passwords grant broad mailbox access, however; consider a dedicated invoice-only mailbox for stronger isolation. Home Assistant stores config entry credentials locally; protect the config directory and backups. Never publish your PDFs, EMLs or credentials.

## Install (custom repository)

When the source has been pushed to GitHub: HACS → Custom repositories → add `https://github.com/PierfrancescoArdino/home-assistant-utility-bills` as Integration, download the default branch and restart Home Assistant. Alternatively copy `custom_components/utility_bills` into the HA configuration directory's `custom_components` directory, then restart. This is a development build, not a published HACS catalog release.

Settings → Devices & services → Add integration → Utility Bills. Set the first IMAP host, TLS port, email username, password, folder and start date. Add further sources via Configure. Then use Configure to add or edit supplies and their allocation rules. One config entry manages multiple independent mailbox sources and properties. Import runs every 15 minutes, at most 25 messages per batch; call `utility_bills.sync` to request another batch. Authentication or label failures abort setup. An import error is counted and can be requeued via `utility_bills.retry_failed`; investigate incorrect labels or unsupported formats first.

## Ledger and reimbursement

Sensors show `Outstanding`, `Pending review`, `Reimbursed`, `Invoice count`, `Review count`, and `Import errors`. The invoice count sensor includes up to 25 recent invoices in `recent_invoices` with each record's `key`. They are intentionally not exposed as downloadable public URLs. Each invoice has a percentage snapshot, so future logic must not silently change old shares.

To approve an invoice after checking the original amount, contract and occupancy:

```yaml
action: utility_bills.review_bill
data:
  invoice: "windtre:electricity:9126000000001"
  decision: approved
```

To record a reimbursement (total received for that invoice, not an increment):

```yaml
action: utility_bills.set_reimbursement
data:
  invoice: "windtre:electricity:9126000000001"
  amount: 25.00
```

Historical invoices already fully reimbursed can be approved and then set to their exact share, or excluded if not relevant. Negative credits reduce the approved balance; they are not reimbursed as positive invoices. Unsupported credit formats are flagged for manual review. No bank payment or tenant message is performed.

Data lives in HA's private storage `utility_bills.<entry_id>` and PDFs in `utility_bills_documents/<entry_id>/` inside the config directory, outside `www`. Back up both before reinstallation; do not delete the integration entry to change settings (a new entry gets a new archive ID). The additive 0.2 migration preserves the existing ledger and saves a private pre-migration copy; do not delete the entry. A complete historical management UI is still planned. Recent invoice attributes can be recorded by HA; optionally exclude that sensor from Recorder if desired.

## Development

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m compileall -q custom_components
```

Only synthetic test data is committed. A live test against the target HA Core version and actual IMAP connection is required before relying on totals. A parser should never assume a missing amount is zero; compare invoice totals and due amounts when available and flag mismatches. Add source fixtures only after anonymization.

## 0.1.1 — import settings

Configure lets you change the received-email start date and shares for new invoices without deleting the entry or changing credentials. Existing records and their shares are retained. The invoice count sensor exposes `import_since` and `mailbox_label` for diagnosis. If zero invoices are found without errors, check the selected label and date, and run Sync. New entries default to January 1 of the current year.

## 0.1.2 — legacy PDF attachments

Accept genuine PDF attachments sent as `application/octet-stream` when the filename ends in `.pdf` and the PDF signature is valid. Older AQP emails use this format. Run `utility_bills.retry_failed` after installing the update and restarting to recover failed imports without duplicating existing invoices.

## Roadmap

See [the proposed design](docs/roadmap.md) for user-defined supplies and allocation rules, full invoice management and optional Google Drive export. Dynamic supplies and invoice share overrides are implemented in 0.2.0. The interactive invoice card and local invoice lifecycle are implemented in 0.3.0; Drive export remains planned.

## 0.2.0 — configurable supplies

New installations no longer ask for fixed electricity, gas, water or condominium percentages. Configure → Add supply / Edit or disable supply manages a persistent, user-defined registry of supply names, property labels, provider and utility codes, exact contract identifiers, default shares (up to two decimal places) and active state. For current parsers use `windtre/electricity` with POD, `windtre/gas` with PDR, or `aqp/water` with contract number. New provider codes can be stored but require a parser to import corresponding invoices.

Existing installations migrate in place: stored PDFs are examined locally, historical contract groups generate inactive supply suggestions, and legacy percentages are used only as proposed defaults. Existing amounts, share cents, reimbursement state, document filenames, seen message UIDs and import errors are preserved. A private `utility_bills.<entry_id>.pre_020` Store snapshot of the old ledger is created before the first migration write. Old settings are retained internally only for rollback; no global percentages are used for allocation. Confirm each suggested supply in Configure, check its contract identifier, set a name/property and enable it. Unresolved old entries retain original shares and require manual assignment if desired.

New invoices match only one active rule with an exact provider + utility + contract ID. Missing, ambiguous or unknown contracts remain unallocated in review; they are not zero-cost invoices and cannot be approved until a share is explicitly assigned. Activating a supply allocates matching unallocated review records; editing a default never changes already allocated records. Disabling a supply stops future matches without deleting historical records. Identity changes for a supply linked to history are rejected; create a new supply instead.

Two extra sensors show Supplies and Unassigned invoices. Raw contract identifiers are not emitted in sensor attributes. Supply IDs are available in the Supplies sensor; use these in the new actions:

```yaml
action: utility_bills.assign_supply
data:
  invoice: "windtre:electricity:9126000000001"
  supply_id: "<supply ID>"
  apply_rule: false
```

This links a compatible active supply, retaining an existing allocation unless `apply_rule: true` is requested. Unallocated review invoices receive the supply default. Alternatively:

```yaml
action: utility_bills.set_invoice_share
data:
  invoice: "windtre:electricity:9126000000001"
  percent: 35.50
```

Both actions require admin authorization and an unreimbursed invoice in review. Approved invoices must be explicitly reopened first. The stored percentage and cents are snapshots; `allocation_revision` counts explicit changes, but a full audit log and effective-dated rules are not implemented yet. Invoice approval, exclusion and reimbursement remain the existing actions. The 0.3.0 card now provides local lifecycle controls; permanent PDF deletion and Google Drive export remain future work.

See [Italian setup guide](docs/setup-it.md) for migration and verification. Rollback must preserve the ledger and PDFs: back up Home Assistant before upgrading; do not delete or overwrite the live archive with the pre-migration snapshot after new changes have been recorded.

## 0.3.0 — interactive invoice management

The included Lovelace card uses authenticated administrator-only WebSocket commands, not the 25-invoice sensor attribute. Add a JavaScript module resource with URL `/utility_bills_static/utility-bills-card.js?v=0.3.2` under Settings → Dashboards → Resources (advanced mode may be required); then add a manual card:

```yaml
type: custom:utility-bills-card
```

The card supports Italian and English according to the HA interface language. Search, filter by year or supply, paginate and expand each invoice. Refresh after external changes; Sync email and Retry failed imports are available from the card. Approve, exclude, reopen, assign an active supply, override the share, record the total reimbursed with a payment date, or record full reimbursement. A downward correction requires a note. The audit trail records actions and payment deltas; the existing balance migrates as a legacy payment with unknown date. All writes are serialized; stale card revisions are rejected.

Archive hides approved/excluded invoices without changing the balance. Remove takes an unreimbursed invoice out of the active ledger and preserves the full record in a private recoverable trash area; its key prevents IMAP retries from reimporting it. Restore returns the original state. A bill with a recorded reimbursement cannot be removed until that balance is explicitly corrected; use Archive instead. No original email or PDF is deleted, and nothing is sent to the tenant. Permanent deletion and bulk actions are not implemented.

New invoice lets administrators transcribe a bill from any supplier and optionally upload a PDF (5 MB max). The manual entry is initially in review, does not automatically interpret unsupported PDFs, and checks invoice identity against the active and removed ledger. For automatic allocations use the matching supply identifier or enter an explicit share. Imported PDF downloads (up to 15 MB) are authenticated through the admin-only WebSocket API; the static route serves the JavaScript card only, not the private archive. Protect HA backups and administrator credentials.

The 0.3.0 migration is additive and idempotent and creates a private `utility_bills.<entry_id>.pre_030` ledger snapshot before saving. Existing share and payment totals are preserved. The eight pre-existing sensors retain their entity IDs; the recent-invoices attribute is retained for compatibility, but audit and payment history are not exposed through it. The card is manually refreshed; a full frontend integration test, auto-refresh subscriptions, automatic manual-PDF parsing, batch operations, permanent document deletion, Edison parsing and Drive export remain future work.

## 0.3.1 — independent mailboxes and properties

A single integration instance manages multiple mailboxes and properties. The mailbox source does not determine the property: an invoice is linked by its exact supplier, utility and contract identifier to a supply, which is independently linked to a property.

- Configure → Add email source / Edit or disable email source: name, TLS IMAP host and port (normally 993), username, password, folder and start date. Gmail app passwords can have grouping spaces removed; other IMAP passwords are preserved literally. An empty password in an edit retains the current credential. Active sources are connection-tested before saving. To change the host, account or folder, add a new source and disable the old one; this avoids UID collisions. Each source polls separately every 15 minutes with a bounded batch of 25 messages. A failing source does not prevent other sources from importing. OAuth-only providers, non-TLS IMAP and STARTTLS are not supported in this release.
- Configure → Add property / Edit property: create a named property with a stable ID. A property can be disabled but its historical invoices remain accessible.
- Configure → Edit supply: choose a property from the registry; optionally assign historical invoices linked to that supply which have no property yet, including removed invoices. This explicit action never modifies amounts, payment status or already assigned property IDs. Changes to a supply's property apply to future invoices; existing invoices retain their property unless explicitly reassigned in review. There is no automatic redistribution of balances.
- The card includes a property selector, an unassigned view, property-scoped totals (all accounting states, regardless of invoice list filters), supply filters and separate mailbox error count. An optional `property_id` card configuration locks the view to a specific property. Obtain IDs from the Properties sensor or the admin list API. The summary sensors still show the aggregate across properties. Import errors are global rather than attributed to a property, since the invoice may be unrecognized.
- Message identity is source ID + UIDVALIDITY + UID. Invoice deduplication uses provider + utility + contract identifier + invoice number (AQP leading zeroes normalized); matching invoice financial fields are checked. Distinct known contracts with identical invoice numbers remain distinct. Ambiguous identities, conflicting amounts or periods are flagged as errors, not merged. Removed records participate in deduplication. Provenance for new arrivals is stored without rewriting existing invoice keys. Legacy messages are namespaced to the original source; per-invoice provenance that was never stored is not fabricated.
- Credentials are stored locally in the integration's private HA Store, never in sensors or public API results. This is not an encrypted vault; protect HA configuration and backups. Only the admin options UI edits credentials. The legacy config entry fields are retained for compatibility.

Migration preserves the active and removed ledger, PDFs, status, payments, audit, keys and historical shares. Existing nonempty property labels become registry entries; supplies with no property remain unassigned until the administrator chooses one. A private pre-migration snapshot with suffix `.pre_031` is saved. The existing email connection becomes the primary source without asking for the password again. Update the card resource URL to `/utility_bills_static/utility-bills-card.js?v=0.3.2` after restarting HA.

Google Drive, OAuth for email, tenant/lease-period management and additional supplier parsers are future work.

## 0.3.2 — localized types, shared expenses and property setup

Supply type is selected from electricity, gas, water or phone, with Italian and English labels depending on the HA UI language (English fallback). The free-form supply name and optional comment distinguish private electricity, communal electricity, etc.; they do not affect matching. The legacy condominium category maps to electricity for matching and display, but existing invoice keys remain stable. Phone is available for manual invoices and supply configuration; no automatic phone parser is included.

After creating a property, choose Add new supply, Link existing supply, or Finish. The new-supply form preselects the property. The existing-supply workflow is also accessible via Configure → Link property to a supply. A supply has one primary recoverable share (existing tenant balance) and any number of additional expense-only shares. Configure, for example, 50% recoverable for the rental property and 50% expense-only for the owner's home. For a personal expense only, use no primary property, recoverable share 0%, then link the owner property as a 100% expense share. Total percentages cannot exceed 100%.

One invoice and PDF appear in every allocated property view. The expense-only property shows its cost, not a second receivable. The global ledger counts each original invoice only once. The existing tenant balance and payment actions remain attached to the primary share; multiple independently reimbursing tenants for the same invoice are not yet supported. Expense-only views are read-only for financial changes: manage the common invoice from All properties or the primary property view. Approvals, archive and removal remain invoice-wide.

Supply rules affect new invoices by default. Choose Apply also to compatible history when linking a property to add a missing secondary share to existing active or removed invoices, without changing primary recoverable cents, payments, statuses or existing secondary shares. If a historical share would exceed 100%, the operation is rejected atomically. Removing a secondary link affects future invoices only. An explicit override on a review invoice must remain within the existing allocation budget. Property expense amounts include review and approved invoices, excluding excluded and removed records. Global expense is the original invoice amount once, not the sum of reimbursements.

Migration adds the secondary allocation snapshot and comment fields without changing the existing ledger balances or document keys. A private pre_032 backup is stored. Update the frontend module resource to `/utility_bills_static/utility-bills-card.js?v=0.3.2` and restart HA. Google Drive is not yet implemented.

## 0.3.3 — native devices and entities

One integration entry and one ledger remain authoritative. Native service devices are grouped by stable IDs: Utility Bills (global), each property, each supply and each mailbox. Shared supplies are represented only once. New objects are discovered dynamically after configuration. All legacy global sensor unique IDs and action names remain unchanged.

Global sensors retain existing aggregate balances and counts, and add total invoice expense, last completed synchronization and an import-problem binary sensor. Mailboxes expose processed-message count (including failed messages), import errors, connectivity and last successful poll. Global and mailbox sync/retry buttons reuse the administrator actions. Each property exposes allocated expense, recoverable balance, reimbursed amount, pending review and invoice counts. Month/year expense and next invoice due are optional, disabled by default; expenses are grouped by invoice issue date, not prorated consumption. Due date is informational, not supplier-payment status. Each supply exposes its latest non-excluded invoice amount/date/due date, invoice count and annual expense, plus non-sensitive allocation metadata. Archived records remain counted; removed and excluded expenses are not included. Secondary expense shares never create tenant receivables.

The original global invoice-count sensor no longer includes the recent_invoices attribute; use the authenticated admin card/API for invoice details instead. Existing scalar states and entity IDs remain compatible. Older external templates using that attribute must migrate to the card. Previously recorded history is not purged automatically. Native entity visibility follows HA permissions; property cards are filters, not per-tenant access control. The admin API still protects the original PDFs.

Actions `utility_bills.sync` and `utility_bills.retry_failed` accept optional `source_id` (omit for all sources). New admin actions archive_bill, unarchive_bill, remove_bill (requires confirm: true), restore_bill reuse the existing ledger lifecycle. Configuration stays in the options flow: source credentials, enablement and supply rules are not exposed as writable entities. Timestamps record actual synchronization attempts/completions, not invented historical values. Source failures preserve the previous success timestamp. No data migration of invoice keys or amounts is needed.

Frontend card is unchanged from 0.3.2. Drive remains planned.
