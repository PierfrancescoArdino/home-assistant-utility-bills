"""Deterministic Italian invoice parsers; no network or Home Assistant imports."""
import re
from datetime import datetime
from decimal import Decimal
from .allocations import share_cents  # Retain the public helper for existing callers.
from io import BytesIO
from html.parser import HTMLParser
from email import policy
from email.parser import BytesParser
from pypdf import PdfReader
from .bands import extract_bands

DATE = r"\d{2}/\d{2}/\d{4}"
MONEY = r"-?\d+(?:\.\d{3})*,\d{2}"

class ParseError(ValueError):
    """An invoice cannot be safely interpreted."""

class _HTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.skip += 1
    def handle_endtag(self, tag):
        if tag in ('script', 'style') and self.skip:
            self.skip -= 1
        if tag in ('td','tr','p','div','br'):
            self.parts.append(' ')
    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def _get(pattern, text):
    match = re.search(pattern, text, re.I)
    if not match:
        raise ParseError('Required field not found')
    return match.group(1)


def iso(value):
    return datetime.strptime(value, '%d/%m/%Y').date().isoformat()


def cents(value):
    return int(Decimal(value.replace('.', '').replace(',', '.')) * 100)



def _record(provider, utility, number, issued, due, start, end, amount, **extra):
    if start > end:
        raise ParseError('Invalid billing period')
    return dict(provider=provider, utility=utility, number=number, issued=issued, due=due,
                period_start=start, period_end=end, amount_cents=amount, **extra)


def windtre(subject, body):
    match = re.fullmatch(r'La tua bolletta\s+(Luce|Gas)\s*:\s*\[([0-9]+)\]', subject.strip(), re.I)
    if not match:
        raise ParseError('Unsupported WindTre subject')
    utility = {'luce':'electricity', 'gas':'gas'}[match[1].lower()]
    text = ' '.join(body.split())
    amount = cents(_get(r'Totale da pagare\s+(?:€\s*)?('+MONEY+r')\s*€?', text))
    due = iso(_get(r'Totale da pagare\s+(?:€\s*)?'+MONEY+r'\s*€?\s*\(('+DATE+r')\)', text))
    issued = iso(_get(r'\b'+re.escape(match[2])+r'\s+('+DATE+r')', text))
    period = re.search(r'('+DATE+r')\s*[-–]\s*('+DATE+r')', text)
    if not period:
        raise ParseError('Missing billing period')
    usage = re.search(r'Consumi\s+(reali|stimati)\s+([\d.,]+)\s*(kWh|Smc)', text, re.I)
    return _record('windtre', utility, match[2], issued, due, iso(period[1]), iso(period[2]), amount,
                   consumption=usage[2] if usage else None, consumption_unit=usage[3] if usage else None,
                   reading_type=usage[1].lower() if usage else None)


def aqp(subject, page):
    if subject and not re.match(r'(?:MyAQP|AQP Facile)\s*-\s*Fattura Online', subject, re.I):
        raise ParseError('Unsupported AQP subject')
    if not re.search(r'Acquedotto Pugliese', page, re.I):
        raise ParseError('Unexpected PDF issuer')
    number = _get(r'Fattura n\.\s*(\d+)', page)
    issued = iso(_get(r'\bDel\s+('+DATE+r')', page))
    due = iso(_get(r'Scadenza\s+('+DATE+r')', page))
    def labeled_amount(label):
        values = {cents(v) for v in re.findall(label + r'\s*€\s*(' + MONEY + r')', page, re.I)}
        if len(values) != 1:
            raise ParseError('Missing or conflicting invoice amounts')
        return values.pop()

    amount = labeled_amount('Totale fattura')
    credit = re.search(r'\bIMPORTO A CREDITO\b', page, re.I) is not None
    deferred = re.search(r'Tale\s+importo\s+Le\s+sarà\s+addebitato\s+sulla\s+prossima\s+fattura', page, re.I) is not None
    if credit:
        if re.search(r'\bIMPORTO DA PAGARE\b', page, re.I):
            raise ParseError('Conflicting AQP payment labels')
        payable = labeled_amount('IMPORTO A CREDITO')
        if (amount >= 0 or payable >= 0 or not re.search(
                r'Tale\s+importo\s+a\s+Suo\s+credito\s+Le\s+sarà\s+detratto',
                page, re.I)):
            raise ParseError('Unconfirmed AQP credit')
    else:
        payable = labeled_amount('IMPORTO DA PAGARE')
        payment_due = re.search(r'IMPORTO DA PAGARE[^\n]*\n(?:[ \t]*\n){0,3}[^\n]*?entro il\s+('+DATE+r')', page, re.I)
        if payment_due:
            if due != iso(payment_due[1]):
                raise ParseError('Conflicting due dates')
        elif not deferred or payable <= 0 or amount <= 0:
            raise ParseError('Missing AQP payment due date')
    period = re.search(r'Periodo dal\s+('+DATE+r')\s+al\s+('+DATE+r')\s*-\s*([^\n]+)', page, re.I)
    if not period:
        raise ParseError('Missing billing period')
    return _record('aqp', 'water', number, issued, due, iso(period[1]), iso(period[2]), amount,
                   reading_type=period[3].strip(), due_cents=payable,
                   **({'payment_deferred': True} if credit or deferred else {}))


def extract_contract(provider, utility, pdf):
    """Best-effort exact identifiers from the original invoice, never email links."""
    try:
        reader = PdfReader(BytesIO(pdf))
        found = set()
        for page in reader.pages[:3]:
            text = page.extract_text(extraction_mode='layout') or ''
            if provider in ('windtre', 'edison') and utility == 'electricity':
                found.update(re.findall(r'\bIT\d{3}E[A-Z0-9]{8,9}\b', text, re.I))
            elif provider in ('windtre', 'edison') and utility == 'gas':
                lines = text.splitlines()
                for i, line in enumerate(lines):
                    if re.search(r'\bPDR\s*:', line, re.I):
                        context = line + '\n' + (lines[i+1] if i+1 < len(lines) else '')
                        found.update(re.findall(r'(?<!\d)\d{14}(?!\d)', context))
            elif provider == 'aqp' and utility == 'water':
                found.update(re.findall(r'\bContratto[ \t]+(\d{6,20})\b', text, re.I))
        found = {value.upper() for value in found}
        return next(iter(found)) if len(found) == 1 else ''
    except Exception:
        # Valid invoices without readable identifiers still enter manual review.
        return ''


def windtre_pdf(page):
    """Read the energy bill cover independently of the notification email."""
    text = " ".join(page.split())
    summary = re.findall(
        rf"IMPORTO DA PAGARE CONSUMI FATTURATI SCADENZA ({MONEY}) € "
        rf"(\d+(?:\.\d{{3}})*(?:,\d+)?) (kWh|Smc) ({DATE})", text, re.I)
    details = re.findall(
        rf"\bN\. (\d+) del ({DATE}) (?:• Scadenza condizioni economiche della tua offerta: {DATE} )?Periodo ({DATE}) [-–] ({DATE}) Numero fattura elettronica",
        text, re.I)
    if len(summary) != 1 or len(details) != 1:
        raise ParseError("Missing or ambiguous WINDTRE bill details")
    amount, consumption, unit, due = summary[0]
    number, issued, start, end = details[0]
    utility = "electricity" if unit.lower() == "kwh" else "gas"
    return _record("windtre", utility, number, iso(issued), iso(due), iso(start), iso(end),
                   cents(amount), consumption=consumption, consumption_unit=unit)


def parse_pdf(pdf):
    """Recognize invoice layouts from document content alone."""
    try:
        page = PdfReader(BytesIO(pdf)).pages[0].extract_text(extraction_mode='layout') or ''
    except Exception as exc:
        raise ParseError('Unreadable PDF text; enter the fields manually') from exc
    for marker, parser in PDF_PARSERS:
        if marker.casefold() in page.casefold():
            record = parser(page)
            record['contract_id'] = extract_contract(record['provider'], record['utility'], pdf)
            if bands := extract_bands(pdf, record):
                record["monthly_bands_kwh"] = bands
            return record
    raise ParseError('Unsupported PDF layout; enter the fields manually')


PDF_PARSERS = (
    ('Acquedotto Pugliese', lambda page: aqp('', page)),
    ('WINDTRE', windtre_pdf),
)


def message_parts(raw):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    return msg, str(msg['Subject'] or '')


def attachment(msg):
    pdfs = [part.get_payload(decode=True) for part in msg.iter_attachments()
            if part.get_content_type() == 'application/pdf'
            or (part.get_content_type() == 'application/octet-stream'
                and (part.get_filename() or '').lower().endswith('.pdf'))]
    pdfs = [pdf for pdf in pdfs if pdf and pdf.startswith(b'%PDF-')]
    if len(pdfs) != 1 or len(pdfs[0]) > 15_000_000:
        raise ParseError('Expected exactly one PDF under 15 MB')
    return pdfs[0]


def parse_message(raw):
    msg, subject = message_parts(raw)
    pdf = attachment(msg)
    if re.match(r'La tua bolletta', subject, re.I):
        part = msg.get_body(preferencelist=('plain','html'))
        if not part:
            raise ParseError('Missing message body')
        body = part.get_content()
        if part.get_content_type() == 'text/html':
            parser = _HTML(); parser.feed(body); body = ' '.join(parser.parts)
        result = windtre(subject, body)
    else:
        try:
            result = parse_pdf(pdf)
            from .drive import original_filename
            for part in msg.iter_attachments():
                if part.get_payload(decode=True) == pdf and original_filename(part.get_filename()):
                    result['original_filename'] = original_filename(part.get_filename())
                    break
            return result, pdf
        except ParseError:
            raise
        except Exception as exc:
            raise ParseError("Unreadable PDF") from exc
    from .drive import original_filename
    for part in msg.iter_attachments():
        if part.get_payload(decode=True) == pdf and original_filename(part.get_filename()):
            result["original_filename"] = original_filename(part.get_filename())
            break
    result['contract_id'] = extract_contract(result['provider'], result['utility'], pdf)
    if bands := extract_bands(pdf, result):
        result["monthly_bands_kwh"] = bands
    return result, pdf
