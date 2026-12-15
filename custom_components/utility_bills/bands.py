"""Read the rolling monthly history, never summing repeated bill snapshots."""
from io import BytesIO
import re
from pypdf import PdfReader

MONTHS = "GEN FEB MAR APR MAG GIU LUG AGO SET OTT NOV DIC".split()
LABELS = ("F1", "F2", "F3")
VALUE = r"(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+)"


def history(text, month, kwh):
    lines = [line.split() for line in text.splitlines() if line.strip()]
    hits = []
    for i, header in enumerate(lines):
        if not 1 <= len(header) <= 12 or not all(m in MONTHS for m in header):
            continue
        block = lines[i+1:i+5]
        if len(block) != 4 or len(block[0]) != len(header):
            continue
        years, *rows = block
        if not all(re.fullmatch(r"20[0-9]{2}", y) for y in years):
            continue
        if any(len(r) != len(header)+1 or r[0] != label
               or not all(re.fullmatch(VALUE, v) for v in r[1:])
               for label, r in zip(LABELS, rows)):
            continue
        indices = [int(y)*12 + MONTHS.index(m) for y,m in zip(years,header)]
        if any(b != a+1 for a,b in zip(indices, indices[1:])):
            continue
        result = {f"{y}-{MONTHS.index(m)+1:02}": [int(r[j].replace(".", "")) for r in rows]
                  for j,(y,m) in enumerate(zip(years,header), 1)}
        if next(reversed(result)) == month and sum(result[month]) == kwh:
            hits.append(result)
    return hits[0] if len(hits) == 1 else {}


def extract_bands(pdf, record):
    """Optional enrichment. A missing chart must never block a valid bill."""
    if record.get("provider") != "windtre" or record.get("utility") != "electricity":
        return {}
    try:
        start, end = record["period_start"], record["period_end"]
        if start[:7] != end[:7] or not start.endswith("-01"):
            return {}
        kwh = int(str(record["consumption"]).replace(".", ""))
        reader = PdfReader(BytesIO(pdf))
        text = "\n".join(p.extract_text(extraction_mode="layout") or ""
                         for p in reader.pages[2:6])
        return history(text, end[:7], kwh)
    except Exception:
        return {}
