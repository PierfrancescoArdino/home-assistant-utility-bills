"""Conservative cover-page measurements for bills already identified by the ledger."""
from datetime import datetime
from decimal import Decimal
from io import BytesIO
import re

from pypdf import PdfReader


def number(raw):
    return Decimal(raw.replace(".", "").replace(",", "."))


def usage(text, row):
    """Match one period and one total. Never sum repeated line items or annual averages."""
    period = (row["period_start"], row["period_end"])
    value = r"(\d+(?:\.\d{3})*(?:,\d+)?)"
    if (row["provider"], row["utility"]) == ("edison", "electricity"):
        found = re.findall(r"\bConsumo fatturato[^\n]*\n\s*" + value + r"\s*kWh\b", text, re.I)
        totals = re.findall(r"\bTOTALI\s+" + value + r"\s*kWh\b", text, re.I)
        dates = re.findall(r"\b(?:Effettivi|Stimati)\s+(\d{2}/\d{2}/\d{4})\s*[-–]\s*(\d{2}/\d{2}/\d{4})", text, re.I)
        if len(found) != 1 or len(totals) != 1 or number(found[0]) != number(totals[0]) or len(dates) != 1:
            return {}
        if tuple(datetime.strptime(d, "%d/%m/%Y").date().isoformat() for d in dates[0]) != period:
            return {}
        return dict(consumption=str(number(found[0])), consumption_unit="kWh")
    if (row["provider"], row["utility"]) == ("aqp", "water"):
        found = re.findall(r"Il consumo dal (\d{2}\.\d{2}\.\d{2,4}) al (\d{2}\.\d{2}\.\d{2,4}) è di "
                           + value + r" metri cubi\b", " ".join(text.split()), re.I)
        if len(found) != 1:
            return {}
        start, end, raw = found[0]
        if tuple(datetime.strptime(d, "%d.%m.%y" if len(d) == 8 else "%d.%m.%Y").date().isoformat()
                 for d in (start, end)) != period:
            return {}
        result = dict(consumption=str(number(raw)), consumption_unit="m³")
        if re.search(r"Consumi stimati già fatturati|conguaglio e acconto", text, re.I):
            result["usage_adjustment"] = True
        if re.search(r"\bstimata\b", text, re.I):
            result["usage_estimated"] = True
        return result
    return {}


def enrich(row, pdf):
    if not pdf or row.get("consumption") not in (None, "") or row.get("provider") not in ("aqp", "edison"):
        return
    try:
        page = PdfReader(BytesIO(pdf)).pages[0].extract_text(extraction_mode="layout")
        row.update(usage(page, row))
    except Exception:
        # Consumption is optional. No PDF text or identifiers should enter logs.
        return
