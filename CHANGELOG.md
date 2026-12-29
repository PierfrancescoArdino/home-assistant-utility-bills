# Changelog

## 1.1.1

- Configure relative Drive archive paths by supply or invoice; show the resolved destination in invoice details. Existing paths remain compatible and moves reuse the tracked file ID.
- Custom WhatsApp statement templates, grouping, and copy-to-clipboard with fallback.
- Single-invoice Drive export and clearer archive states.

- Separate the invoice/supplier register from property reimbursements via `view_mode`. The supplier register shows original amounts and supplier status, and never opens an unscoped statement. Property mode shows allocated costs and permits reimbursement for the selected property only.
- Preserve the combined mode for existing dashboards; disable statement actions until a valid property is selected.
- No ledger migration or changes to import logic. Update the existing dashboard resource to `/utility_bills_static/utility-bills-card.js?v=1.1.1` after installation.

## 1.1.0

- Responsive overview, separate supplier deadlines and reimbursements, compact supply cards with historical consumption sparklines, expandable invoice filters and shared statistics controls.
- Optional spending/consumption comparison separates physical units and excludes duplicate adjustment volumes. Stable, configurable colors and a visual editor for card options.
- Dynamic property and supply collections with grid or tab layouts, reusable YAML card templates, exclusions, ordering and per-item overrides. New properties and supplies appear without editing the dashboard.
- Separate configuration and source-health cards, with an optional filter for paused or experimental portal sources. Google Drive connectivity is shown independently.
- No ledger migration, entity renaming or change to acquisition logic. Update the existing dashboard resource to `/utility_bills_static/utility-bills-card.js?v=1.1.0` after installing the integration. See `docs/dashboard.md`.

## 1.0.0

- First stable Utility Bills release. The integration keeps the `utility_bills` domain, entity identifiers, local register and stored PDFs from 1.0.0rc6.
- Manage properties, shared expenses, supplier payments and reimbursements from one register with optional Google Drive archiving.
- Monitor email, Edison and MyAQP connections and view invoices, PDFs and sync status from the dashboard.
- Use email for WINDTRE electricity and gas. IMAP checks the selected folder every 15 minutes. The experimental HTTP profile can be paused independently. Existing profiles keep their settings.
- Show a paused portal separately from mailbox health. Distinguish an OAuth token refresh from a confirmed energy session renewal.

Back up the Home Assistant configuration and invoice originals before updating. Install the release in HACS, restart Home Assistant and update the existing JavaScript module to `/utility_bills_static/utility-bills-card.js?v=1.0.0`. Keep one copy of the resource and reload the dashboard.

## 0.4.0

- Local setup with optional IMAP, PDF inbox, manual entry and an experimental external MyAQP worker.
- Effective-dated equal, percentage and thousandth allocations across properties with separate recovery percentages, an explicit outside share and per-invoice overrides.
- Approved-only spending totals and separate pending expense. Supplier settlement and per-property tenant reimbursements have independent histories.
- Optional OAuth Google Drive destination with user-selected New and Paid folders, per-supply overrides, durable retry and explicit export of historical originals.
- Private additive migration from 0.3.3. Existing invoice IDs, original filenames, reimbursements and source cursors are retained.
- Automated checks for multi-property accounting, failed uploads, application setup and the card.

## 0.3.3

- Stable native service devices for properties, supplies and mailbox sources.
- Native property and supply metrics, diagnostic connectivity and synchronization timestamps.
- Scoped sync/retry buttons and lifecycle admin actions, compatible existing entity IDs.
- Remove bulky recent invoice details from the aggregate sensor; admin card remains authoritative.
- Pure aggregate metric regression tests, including shared expenses and removed/archived records.

## 0.3.2

- Localized electricity/gas/water/phone presets and optional supply notes.
- Property creation wizard with new/existing supply choices.
- Additional expense-only property links and explicit historical assignment; retain one primary recoverable share and one invoice/PDF.
- Property expense totals, over-allocation protection, stable legacy invoice keys and private migration snapshot.

## 0.3.1

- Multiple independent TLS IMAP mailbox sources; per-source connection health and UID namespaces.
- Stable property registry and supply associations with optional explicit historical backfill.
- Property-scoped card filters and balances; optional locked property view.
- Contract-aware cross-mailbox deduplication including removed invoices, with conservative conflict handling.
- Private migration snapshot preserving ledger and existing connection; new source/property diagnostic sensors.

## 0.3.0

- Bundled interactive administrator-only invoice card with search, filters and pagination.
- Approval, exclusion, reopening, allocation editing, dated reimbursement corrections and audit history.
- Independent archive state and recoverable removal with duplicate-import protection.
- Manual invoice creation with optional PDF; authenticated PDF download.
- Additive migration and private pre-migration snapshot; preserve previous ledger totals.
- Regression tests for lifecycle, validation and migration; frontend JavaScript syntax check.

## 0.2.0

- Separate connection configuration from a dynamic supply registry.
- Extract POD/PDR/AQP contract identifiers from original PDFs; match exact active rules only.
- Migrate existing invoices without changing shares, status or payment state; private pre-migration snapshot.
- Add native configuration menu for supply creation, editing and deactivation.
- Add admin-only actions for assigning supplies and overriding shares on review invoices.
- Report unassigned invoices separately; prevent approval without a defined allocation.
- Add regression tests for migration, multi-contract matching, rounding, conflicts and invoice allocation.

## 0.1.2

- Legacy AQP generic-MIME PDF attachment support.

## 0.1.1

- Change import start date via options without recreating the integration.

## 0.1.0

- Initial IMAP, WindTre/AQP parsers, ledger, PDF archive and review/reimbursement actions.
