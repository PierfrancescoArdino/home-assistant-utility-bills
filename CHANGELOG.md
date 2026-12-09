# Changelog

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
