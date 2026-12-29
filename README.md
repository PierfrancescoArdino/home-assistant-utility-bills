# Utility Bills for Home Assistant

Utility Bills keeps a local register of invoices, supplier payments and tenant reimbursements. One installation can manage several properties and contracts. A condominium water invoice can appear under each participating apartment and still count once in the global accounts. The first setup needs no mailbox or cloud account.

[Guida alla configurazione in italiano](docs/setup-it.md)

## Install and open the register

The minimum supported Home Assistant version is 2026.1. Install the integration from this repository through HACS as a custom **Integration**, or copy this version’s `custom_components/utility_bills` directory into your Home Assistant `custom_components` directory. Restart Home Assistant and open **Settings → Devices & services → Add integration → Utility Bills**. For a stable installation choose the latest numbered release. The GitHub tag and the manifest use the same version, such as `1.0.0`.

1. Open **Configure** to create properties and supplies. Give each active supply its own provider code, utility type and contract identifier. Electricity uses the POD, gas uses the PDR, and AQP uses the water contract number. Custom utility types are supported.
2. Add `/utility_bills_static/utility-bills-card.js?v=1.1.0` as a JavaScript module under **Settings → Dashboards → Resources**. Update the existing resource URL when upgrading. Add a manual card to an administrator dashboard.

```yaml
type: custom:utility-bills-card
title: Bollette
```

The optional card setting `property_id` fixes the view to a property. The Properties sensor lists IDs. Each property, supply and source has a native HA device with aggregate sensors. Use the card to access individual invoices and originals.

## Invoices and allocations

All imports start in review. Approval books the full invoice cost once, the cost allocated to each managed property, and any recoverable shares. A review bill contributes only to pending amounts. Excluded and removed bills contribute zero. Archived approved bills retain their accounting effect. A supplier payment can already be recorded during review. A tenant reimbursement requires approval. Supplier payment and tenant reimbursement are separate dated movements. Enter the cumulative amount received or paid and add a note for corrections.

In **Allocations and Google Drive → Allocation rules**, select a supply, an effective date and the participating properties. Choose equal shares, percentages or thousandths and enter the recoverable percentage **of each property's share**. For a cost-only allocation, set recovery to zero. A partial condominium allocation requires explicit assignment of the remainder outside the managed properties. Rounding allocates whole cents deterministically, including credit notes. For example, €123.45 split 60/40 produces €74.07 and €49.38. The global cost is €123.45, even when both properties are fully recoverable.

Each new invoice keeps the applied rule and amounts. A bill spanning an effective-date change requires an explicit allocation in the card before approval. Editing a supply rule does not recalculate settled history. The legacy primary-share and secondary cost-only settings continue to operate for contracts without an applicable versioned rule.

## Document sources

| Source | How it works |
| --- | --- |
| Manual | Select a supply or enter provider, type and invoice fields. A PDF is optional and can be attached later. Recognized PDFs prefill the form. |
| PDF inbox | Enable the inbox in Configure. Copy a finished PDF to the displayed directory. Home Assistant checks the inbox every 15 minutes. |
| IMAP | Add one or more TLS mailboxes, each with a folder and starting date. Gmail accepts an app password. Eligible messages are fetched read-only. |
| WINDTRE | Use the IMAP reader for electricity and gas invoices with PDF attachments. The optional HTTP portal in Connections is experimental. |
| Edison | Daily bill scan. Missing PDFs (404) remain pending and eligible on the next scan. |
| MyAQP | Experimental [direct HTTP sync](docs/aqp-diretto.md) from Home Assistant daily. Opt-in session checks are independent of bill downloads. IMAP is an independent alternative. The [legacy connector](docs/aqp-sessione.md) remains available. |

For WINDTRE, keep the POD and PDR supplies active. Select a mailbox folder that receives the original invoice emails. Mail is checked every 15 minutes. To suspend a portal profile, open **Configure → Connections**, manage the connection and pause that profile. Email, saved PDFs and invoice history stay available. An active portal checks for bills daily. Each supply can be linked to one portal profile. If the site requires interactive verification, automatic renewal may fail.

The AQP reader recognizes its supported invoice layout from PDF content. Any supplier can be entered manually. Unsupported originals from automatic sources appear under **Documents to review** when a PDF is available. The card accepts uploads up to 5 MB. Automatic PDF sources accept up to 15 MB. Cross-source matches use the supplier, utility type, invoice number and contract, with document hashes as positive evidence when a contract is missing. Conflicts require review. Removing and restoring invoices preserves the import history.

## Google Drive

Drive is an optional destination for original PDFs. Connect it by adding Utility Bills a second time and completing the Google OAuth flow. Choose two writable folders with Google Picker in the card. Default routing sends the new original to **New** and moves the same Drive file to **Paid** when the supplier balance is fully settled. An optional policy moves it once all recoverable property shares have been reimbursed. Per-supply routes override the default route.

The queue and remote file ID are stored in the ledger. A network interruption can be retried on the next sync. A missing original remains pending until attached. Existing invoices are exported only when historical export is explicitly selected. Removing a local invoice does not delete a Drive file. The local PDF archive remains available with Drive disconnected. [Google Cloud and Home Assistant setup](docs/setup-it.md#google-drive)

## Upgrade and verification

When upgrading from a release candidate to 1.0.0, keep the existing Utility Bills entries and update the dashboard resource in place. The domain `utility_bills` and entity identifiers are unchanged.

Before the first 0.4.0 migration, Home Assistant saves a private snapshot named `utility_bills.<entry_id>.pre_040` in its storage. Migration preserves invoice keys, local PDF names, balances, removed invoices and source cursors. Historical supplier-payment status starts as unknown. An existing tenant reimbursement is not evidence that the supplier was paid. Review invoices previously included in expense sensors now appear in the separate pending expense.

The local originals live in `utility_bills_documents/<entry_id>/` under the HA config directory. Include this directory and the private HA storage in backups. For rollback after new activity, restore a coordinated backup of code, ledger and originals.

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
node --check custom_components/utility_bills/frontend/utility-bills-card.js
```

The CI workflow also runs the configuration flows, PDF inbox, card and payments against a disposable Home Assistant instance. The Drive transport and portal layout checks use synthetic documents. [Module boundaries and extension points](docs/roadmap.md)

### Dashboard modules

One Utility Bills installation shares its ledger across portal and email adapters. Manage individual connections in Options. An expired portal login raises a Repairs warning. Load the single Lovelace module `/utility_bills_static/utility-bills-card.js?v=1.1.0` for the register, overview, supply, property, statistics, estimate, deadlines, connections, configuration and dynamic collection views. These views require administrator access. The new views use Italian labels. See the [Italian setup guide](docs/setup-it.md) for calculation assumptions.

For a reusable, data-driven dashboard, see [dashboard configuration](docs/dashboard.md). No property, account or supply IDs are required for automatic collections. The card YAML and visual editor control presentation; the integration's configuration flows manage the underlying records and credentials.
