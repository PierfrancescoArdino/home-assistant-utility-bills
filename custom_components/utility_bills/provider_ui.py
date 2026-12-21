"""Non-sensitive, property-scoped summaries for the admin card."""
from .sharing import belongs
from .supplies import find_supply


def enrich_list(db, result, property_id):
    """Count all relevant bills independently of the current list filter and page."""
    by_id = {}
    for supply in result["supplies"]:
        if supply["provider"] in ("edison", "aqp", "windtre"):
            by_id[supply["id"]] = supply["bills"] = dict(total=0, review=0, pdf=0)
    for row in db["invoices"].values():
        counts = by_id.get(row.get("supply_id"))
        if counts is None or not belongs(row, property_id):
            continue
        counts["total"] += 1
        counts["review"] += int(row["status"] == "review" and not row.get("archived"))
        counts["pdf"] += int(bool(row.get("document")))

    for summary in result["sources"]:
        source = db["sources"][summary["id"]]
        provider = source.get("provider")
        if source.get("kind") not in ("portal", "aqp_http") or provider not in ("edison", "aqp", "windtre"):
            continue
        summary["provider"] = provider
        selected = source.get("links", {}) if source.get("kind") == "aqp_http" else source.get("selected", [])
        ids = set()
        for item in selected:
            if provider == "edison":
                sid = find_supply(db["supplies"], dict(provider=provider, utility=item["utility"],
                                                       contract_id=item["point"]))
            else:
                sid = item
            if sid in by_id:
                ids.add(sid)
        summary["supply_ids"] = sorted(ids)
        summary["selected_count"] = len(selected)
    result["aqp_local_check"] = True
