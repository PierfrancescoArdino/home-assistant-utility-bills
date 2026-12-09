# Roadmap: configurable supplies and invoice management

Status: the core of 0.2 is implemented in 0.2.0 (dynamic registry, exact identifiers, migration, allocation overrides). Effective-dated rules, full revision history and the management UI remain future work. The current version has been smoke-tested on a live Home Assistant instance: historical WindTre and AQP imports, legacy MIME support, options reload, and review totals. No personal invoice data is included in this repository.

## 0.2 — decouple sources, supplies, allocation and ledger

- Connection configuration: IMAP credentials, label, initial received-email date and polling settings only. No fixed electricity/gas/water/condominium fields.
- Supply registry: user-created, edited and archived supply records with stable IDs, display names, parser/provider, utility type, optional property identifier, and exact matching identifiers (POD, PDR, water contract or equivalent). Multiple supplies of the same type/provider must work. Extract and cross-check contract identity from original invoices; never silently allocate an ambiguous or unmatched invoice. Support manual assignment.
- Separate allocation rules from import: a supply has a configurable default tenant share, optionally effective-dated. A bill can have an explicit override before approval. Store monetary values as integer cents and shares as decimal strings; calculate once and persist the applied rule and share snapshot. Do not silently recalculate approved or reimbursed invoices after rule edits. Any correction must be explicit, auditable and compatible with existing reimbursement amounts.
- Implemented using a native HA OptionsFlow menu and a registry in the same private Store as the ledger. This keeps ledger and allocation changes atomic without requiring subentry migration or custom frontend code. Legacy suggestions are inactive until confirmed. The full management UI remains planned.
- Migrate the existing config entry and ledger in place. Preserve invoice keys, documents, statuses, reimbursements, original shares, seen UIDs and import errors. Initialize legacy allocation defaults from the existing settings; unresolved historical supply identities require user confirmation. Test migrations, rollback and repeated reloads; back up ledger and PDFs before deployment.

## 0.3 — full invoice management UI

- Authenticated admin management panel (or a Lovelace card backed by admin-authorized APIs), with paginated/searchable invoice list, filters by supply, period, status and year, summary totals, and invoice details.
- Approve, exclude, reopen, change assignment or allocation when allowed; distinguish review state from payment state and archive state. Record partial/full tenant reimbursements as dated ledger transactions, with corrections and history. Supplier payment is a separate concept.
- Bulk actions show a preview and confirmation. Never automatically approve an old invoice or assume it was reimbursed. Keep approved balances independent of pending review.
- Archive processed invoices to hide them from the active list without changing totals or losing history. Explicit removal from the ledger is a separate action with impact preview; protect reimbursed invoices and preserve a minimal deduplication tombstone so IMAP does not restore removed invoices. Support restore/reimport by explicit action. Do not delete original email. Permanent document deletion needs separate confirmation; no automatic deletion from Drive.
- Authenticated PDF preview/download; never serve personal PDFs under /local or www. Manual PDF upload and manual invoice entry for suppliers not yet supported; parser failures should be reviewable with actionable diagnostics. Avoid exposing contract IDs and complete invoices in ordinary sensor attributes.
- Add an Edison parser only after validating representative actual invoices; handle credits and overlapping adjustments without double counting.

## 0.4 — optional Google Drive export

- Separate optional export adapter; local archive remains authoritative. Select an explicitly authorized destination folder using Google OAuth, with minimal scopes (prefer drive.file and app-created/selected files). Validate supported Home Assistant OAuth and Drive APIs before implementation; the ChatGPT Drive connection is not a runtime credential for HA.
- Export an original PDF manually or by a configurable policy (e.g. approved only). Default off. Organize by property / year / supply using safe names. Track Drive file ID, destination, checksum and export timestamp locally for idempotent retry, even after restart. Never treat a successful upload as tenant payment.
- Use authenticated requests and secure local token storage. No public sharing, no overwriting unrelated files, no deletion from Drive unless separately requested. Report upload errors and permit retries without duplicating files.
- Optional CSV ledger and monthly statement export later. Never send statements or share folders with third parties automatically.

## Acceptance criteria

- Existing ledger survives migration with identical approved and pending totals and no lost PDF.
- Two contracts of the same utility/provider can use different rules; adding a fifth supply requires no code changes.
- A changed default only affects future/unapproved invoices after explicit application; unmatched contracts never become approved debts.
- Tests cover cent rounding, duplicates, partial payments, negative credits, deletion tombstones, restore, batch operations and authorization.
- Drive export is opt-in and idempotent, including interrupted requests and expired tokens.
- Verify on a live HA instance with anonymized/synthetic regression fixtures; do not commit actual invoices, addresses, identifiers or secrets.

## 0.3.0 implementation notes

Implemented: bundled admin-only Lovelace card, full paginated ledger, supply/year/status/search filters, invoice-level approval/exclusion/reopen, allocations, dated reimbursement deltas and corrections, audit events, separate archive state, recoverable removal with deduplication, restore, authenticated PDF download and manual entry with optional PDF. A private pre-0.3 migration snapshot is created. Remaining: batch operations, permanent deletion with a separate confirmation, supplier-specific manual PDF extraction, detailed import-error recovery UI, real frontend integration tests and live end-to-end checks, Edison and Google Drive. Supplier payment is not inferred from tenant reimbursement.

## 0.3.1 implementation notes

Independent TLS IMAP sources, stable property IDs, supply-to-property assignment, property-scoped card totals and filters, per-source UID namespaces, cross-source deduplication and source health are implemented. The original source and existing ledger are migrated in place, including removed invoices. Existing property labels are mapped into a registry; blank associations require explicit assignment. Source identity changes use a new source rather than reusing a cursor. Email OAuth, additional supplier parsers, property-specific sensors and lease/tenant accounting remain future work. Proceed to 0.4 Google Drive only after live feedback.

## 0.3.2

Localized type presets and optional supply descriptions, property onboarding wizard, many-to-many expense links with per-invoice snapshots and a single recoverable primary share. Independent reimbursements for multiple tenants sharing a bill remain a later accounting feature. Drive remains next after feedback.

## 0.3.3

Native device grouping, scoped aggregate sensors, diagnostic timestamps, mailbox buttons and source-scoped actions. One ledger remains authoritative. No per-invoice entities or duplicate shared-supply devices. Configuration remains in Options; Drive destinations can follow the same device pattern.
