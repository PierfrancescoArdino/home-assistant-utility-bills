# Dashboard configuration (1.1)

Use Home Assistant's visual card editor or the card YAML editor. Load a single module:

```yaml
url: /utility_bills_static/utility-bills-card.js?v=1.1.1
type: module
```

All cards require an administrator. The dashboard configuration changes presentation only: add and edit properties, supplies, allocation rules, sources and credentials in the integration's configuration flows. Do not put credentials in Lovelace YAML.

## Automatic collections

The collection loads active supplies or properties from the existing register. There is no need to specify IDs unless selecting a subset, ordering entries or customizing an individual item.

```yaml
type: custom:utility-collection-card
collection: supplies
layout: grid
min_width: 310
card_templates:
  - type: custom:utility-supply-card
    compact: true
    show_trend: true
    trend_points: 6
```

```yaml
type: custom:utility-collection-card
title: Immobili
collection: properties
layout: tabs
card_templates:
  - type: custom:utility-property-card
    details: false
  - type: custom:utility-bills-card
    view_mode: property
    show_report: true
    show_providers: false
    show_metrics: false
    collapsible_filters: true
    filters_open: false
```

| Collection option | Description |
| --- | --- |
| `collection` | `supplies` or `properties` |
| `layout` | `grid` (default) or `tabs` |
| `min_width` | Responsive column minimum, 200–900 px, default 320 |
| `include_inactive` | Include deactivated entries, default false |
| `include_ids` | Optional ordered subset; omit for automatic discovery |
| `exclude_ids` | Optional excluded IDs |
| `initial_id` | Initial tab, if available |
| `labels` | Optional mapping of IDs to tab labels |
| `card_templates` | List of Utility Bills card configurations |
| `overrides` | Optional mapping ID → card type → individual overrides |

For example, override one supply title without changing the general template:

```yaml
overrides:
  example-supply-id:
    custom:utility-supply-card:
      title: Luce comune
      accent_color: '#c47727'
```

The collection always injects the selected property or supply ID, after overrides, so the child stays scoped to the correct record. It refreshes discovery every minute while visible. Existing `utility-homes-card` configurations remain supported.

## Separate configuration and connections

```yaml
type: custom:utility-configuration-card
title: Configurazione Utility Bills
metrics: [properties, supplies, sources, drive]
show_paused: false
show_windtre_http: true
show_actions: true
```

```yaml
type: custom:utility-connections-card
title: Stato delle sorgenti
show_paused: false
show_windtre_http: true
show_drive: false
show_last_success: true
show_actions: true
```

A paused WINDTRE HTTP portal is hidden when `show_paused: false`; an active portal appears automatically. Set `show_windtre_http: false` to always hide that specific portal even when active. This does not change sources, supplies, PDF history or email import. `source_ids`, `exclude_source_ids`, `source_labels`, `compact` and `details_path` further customize the connection card. Configuration metrics count active records; inactive records are included in configured property/supply totals. A Google Drive connection is not a guarantee of successful upload for every invoice.

## Overview and invoice register

```yaml
type: custom:utility-overview-card
metrics: [month, reimbursement, review, year]
```

```yaml
type: custom:utility-deadlines-card
limit: 5
bills_path: /my-utilities/bills
```

The overview uses approved bills by issue date. Unknown supplier payment status is shown separately from known unpaid/partial bills; it is not evidence that a bill is unpaid. Deadline amounts are original invoice amounts, not a balance.

```yaml
type: custom:utility-bills-card
title: Registro bollette
view_mode: supplier
show_report: false
initial_status: all
show_metrics: false
show_providers: false
collapsible_filters: true
filters_open: false
allow_manual: true
page_size: 20
language: it
```

Optional `property_id`, `supply_id`, `notify_service`, `whatsapp_number`, `compact`, `show_windtre_http` and `show_providers` remain available. Invoice actions retain their original administrator and approval requirements.

## Statistics

```yaml
type: custom:utility-statistics-card
basis: issued
chart: bars
measure: EUR
group_by: provider
show_supply_filter: true
show_chart_options: true
chart_options_open: false
show_legend: true
stacked: true
show_comparison: true
comparison_open: true
colors:
  windtre: '#167c7d'
  edison: '#c47727'
  aqp: '#397fad'
```

Optional `property_id`, `supply_id`, `year`, `title`, `icon` and `accent_color` allow fixed context. Select issue date or estimated competence (daily allocation), cost, consumption, or average cost. The comparison uses the same year/month/supply/basis, excludes adjustments with duplicated volume, and groups each physical unit independently. It covers only invoices with usable consumption; it is not total spending over the entire ledger. For a property, allocated cost is compared with the full supply consumption and is explicitly labeled as such. A color follows the same provider or supply ID across filtering. For additive measures, stacked monthly bars use those colors; months with negative group totals instead show the net balance. Set `stacked: false` to use a single-color chart.

## Extending the frontend

- `utility-bills-card.js`: invoice management and register editor.
- `utility-cards.js`: read-only ledger views and their editors.
- `utility-collections.js`: discovery, layout, child configuration and configuration summary.
- The backend continues to expose the same administrator-only list, PDF, and service APIs. No separate database or card-specific billing rules.

The same files work from the integration's static endpoint and from a preview directory, thanks to relative module imports. On upgrade, use the integration resource and remove the preview resource rather than loading both. A reload or frontend cache reset may be necessary.

## Register modes (1.1.1)

- `view_mode: supplier`: original invoice amounts, supplier payment status, review and archival. No statement button or reimbursement-edit actions.
- `view_mode: property`: use a property-scoped card or a property collection. Shows the allocated cost and outstanding reimbursement; statement and payment actions apply to the selected property. Supplier settlement, invoice review and lifecycle actions belong to the general register. Settings show only the contact for that property.
- `view_mode: combined` (default): keeps the previous mixed register for compatibility. The statement button is disabled until a valid property is selected. `show_report: false` hides it independently.

These modes change presentation only, not the underlying ledger or API permissions. The general register retains allocation and Drive settings.

### Google Drive

Invoice details distinguish a missing destination from an invoice not included in export. `show_drive_export: false` hides the individual export action. The action requires an existing PDF and a configured eligible route, uses the current folder configuration, and preserves payment status. It queues the invoice rather than claiming the upload is complete.


Archive destinations are selected in the following order: individual invoice, supply, property, default. Open an invoice in the supplier register and expand Custom destination to override the two root folders, settlement criterion and relative subfolder. Use the empty subfolder to archive directly in the chosen root, or e.g. `condominio/{year}`. Supported placeholders are `{year}` (end of billing period), `{category}` (default localized utility), `{utility}` and `{provider}`. Existing configurations retain their original behavior. A changed destination moves the same tracked PDF; it does not create another copy. Show path displays the calculated destination, not a separate guarantee of upload.

For a condominium electricity supply, configure its supply-level route with the inherited property roots and criterion, and set `condominio/{year}`. The actual utility remains electricity for parsing and statistics.

Set `show_supplier_payment: false` to hide supplier payment status and recording controls in a card. This is presentation only; it does not change settlement accounting or Drive rules. The invoice archive and payment editors use full-width expandable sections and responsive form columns.

### PDF filenames on Drive

Set a filename in the Google Drive destination editor at default, property, supply or invoice level. Empty uses the original filename when captured from an email attachment, local PDF inbox or manual upload; older imports and portal responses without filename metadata use the generated date/provider/invoice-number name. The extension `.pdf` is appended automatically. A literal name overrides one invoice; a template applies to the selected scope. Example: `elettricità_{mese}_{anno}` → `elettricità_novembre_2026.pdf`. `{mese}` is the Italian name of the billing-period end month, `{mm}` / `{month}` its two-digit number, `{anno}` / `{year}` the billing-period end year; other placeholders: `{category}`, `{utility}`, `{provider}`, `{number}`, `{issued}`, `{period_start}`, `{period_end}`. Saving a rule can rename already-synchronized originals without uploading another copy. Use `{number}` to distinguish invoices sharing one month. The original local storage path is unchanged.
