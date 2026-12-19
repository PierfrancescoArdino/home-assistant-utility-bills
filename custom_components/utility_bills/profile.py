"""Reversible entity defaults. Never delete ledger or registry entries."""

GLOBAL = {"cost", "outstanding", "reimbursed", "review_count", "count", "problem", "last_sync", "sync"}
HOME = {"cost", "month_cost", "year_cost", "next_due"}
BALANCE = {"outstanding", "reimbursed", "open_bills"}
SUPPLY = {"latest_amount", "latest_issued", "latest_due", "year_cost"}
SOURCE = {"connected", "last_success"}


def enabled(data, scope, oid, key):
    if scope == "global":
        return key in GLOBAL
    if scope == "source":
        return key in SOURCE and any(s["id"] == oid and s["active"] for s in data["sources"])
    if scope == "supply":
        return key in SUPPLY and data["supplies"][oid]["active"]
    if not data["properties"][oid].get("active", True):
        return False
    if key in HOME:
        return True
    if key not in BALANCE:
        return False
    metrics = data["metrics"]["property"].get(oid, {})
    return (any(metrics.get(k) for k in BALANCE) or
            any(s["active"] and s.get("property_id") == oid and float(s.get("percent") or 0) > 0
                for s in data["supplies"].values()))


def apply_profile(hass, entry, compact):
    from homeassistant.helpers import entity_registry as er
    registry = er.async_get(hass)
    data = entry.runtime_data.snapshot()
    prefix = entry.entry_id + "_"
    groups = [("global", "", prefix)]
    for scope in ("property", "supply", "source"):
        ids = ([s["id"] for s in data["sources"]] if scope == "source" else
               data["supplies" if scope == "supply" else "properties"])
        groups.extend((scope, k, f"{prefix}{scope}_{k}_") for k in ids)
    groups.sort(key=lambda t: -len(t[2]))
    for row in er.async_entries_for_config_entry(registry, entry.entry_id):
        if row.platform != "utility_bills" or row.disabled_by not in (None, er.RegistryEntryDisabler.INTEGRATION):
            continue
        for scope, oid, start in groups:
            if row.unique_id.startswith(start):
                key = row.unique_id[len(start):]
                if not row.translation_key or key != row.translation_key:
                    break
                desired = None if not compact or enabled(data, scope, oid, key) else er.RegistryEntryDisabler.INTEGRATION
                if row.disabled_by != desired:
                    registry.async_update_entity(row.entity_id, disabled_by=desired)
                break
