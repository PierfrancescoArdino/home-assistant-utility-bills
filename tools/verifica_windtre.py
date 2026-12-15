"""Verifica offline i PDF di una registrazione WINDTRE. Richiede pdftotext."""
import argparse
import base64
import hashlib
import json
import os
import tempfile
import re
import shutil
import subprocess
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit


def entries(har):
    for entry in har['log']['entries']:
        url = urlsplit(entry['request']['url'])
        host = url.hostname or ''
        if url.scheme != 'https' or not any(host == d or host.endswith('.' + d)
                for d in ('windtre.it', 'windtrelucegas.it')):
            continue
        if entry['response']['status'] != 200:
            continue
        path = url.path
        bill = re.search(r'/api/v1/customer/contract/[^/]+/bill/?$', path)
        download = re.search(r'/api/v1/document/download/[^/]+/?$', path)
        if not (bill or download):
            continue
        content = entry['response'].get('content', {})
        data = content.get('text', '')
        if content.get('encoding') == 'base64':
            data = base64.b64decode(data)
        try:
            body = json.loads(data)['body']
        except (ValueError, KeyError, TypeError):
            continue
        if isinstance(body, dict):
            yield path if bill else None, body


def pdfs(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == 'base64Content' and isinstance(child, str) and child.startswith('JVBERi0') and len(child)<=20000000:
                yield base64.b64decode(child, validate=True)
            elif isinstance(child, (list, dict)):
                yield from pdfs(child)
    elif isinstance(value, list):
        for child in value:
            yield from pdfs(child)


def cover(pdf):
    proc = subprocess.run(['pdftotext','-layout','-f','1','-l','1','-','-'],
                          input=pdf, capture_output=True, timeout=15, check=True)
    text = ' '.join(proc.stdout.decode('utf-8').split())
    numbers = re.findall(r'\bN\.\s*(\d+)\s+del\s+\d{2}/\d{2}/\d{4}', text, re.I)
    totals = re.findall(r'IMPORTO DA PAGARE CONSUMI FATTURATI SCADENZA\s+(-?[\d.]+,\d{2})\s*€\s+[\d.,]+\s*(?:kWh|Smc)\s+(\d{2}/\d{2}/\d{4})', text, re.I)
    if len(numbers) != 1 or len(totals) != 1:
        raise ValueError()
    amount, due = totals[0]
    return numbers[0], Decimal(amount.replace('.','').replace(',','.')), datetime.strptime(due,'%d/%m/%Y').date().isoformat()


def deliver(directory, pdf):
    destination = directory / ('windtre-' + hashlib.sha256(pdf).hexdigest() + '.pdf')
    if destination.exists():
        if destination.is_symlink() or destination.read_bytes() != pdf:
            raise OSError('File di destinazione in conflitto')
        return False
    with tempfile.NamedTemporaryFile(dir=directory, suffix='.part', delete=False) as handle:
        temporary = Path(handle.name)
    try:
        temporary.write_bytes(pdf)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return True


def verify(har, directory=None):
    rows, documents = {}, {}
    for path, body in entries(har):
        if path:
            for row in body.get('result', []):
                if isinstance(row, dict):
                    rows[path, json.dumps(row, sort_keys=True)] = row
        else:
            for pdf in pdfs(body):
                documents[hashlib.sha256(pdf).digest()] = pdf
    counts = Counter()
    for pdf in documents.values():
        try:
            number, amount, due = cover(pdf)
        except (ValueError, subprocess.SubprocessError):
            counts['PDF illeggibili o formato sconosciuto'] += 1
            continue
        matches = [r for r in rows.values() if number in r.values()]
        if len(matches) != 1:
            counts['Numero assente o ambiguo'] += 1
        elif (str(matches[0].get('expiryDate'))[:10] == due
              and isinstance(matches[0].get('totalAmount'), (int,float))
              and Decimal(str(matches[0]['totalAmount'])) == amount):
            counts['Verificati'] += 1
            if directory is not None:
                saved = deliver(directory, pdf)
                counts['Depositati' if saved else 'Già presenti'] += 1
        else:
            counts['Importo o scadenza discordanti'] += 1
    return {'PDF distinti':len(documents), **counts}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('har', type=Path)
    parser.add_argument('--inbox', type=Path, help='Cartella PDF già esistente, anche montata da Home Assistant')
    args = parser.parse_args()
    if args.inbox is not None and not args.inbox.is_dir():
        parser.exit(2, 'Seleziona una cartella inbox esistente.\n')
    if not shutil.which('pdftotext'):
        parser.exit(2, 'Serve pdftotext (pacchetto poppler su Arch).\n')
    try:
        if args.har.stat().st_size>100*1024*1024:
            raise ValueError()
        result = verify(json.loads(args.har.read_bytes()), args.inbox)
    except (OSError, ValueError, KeyError, TypeError):
        parser.exit(2, 'Verifica il file HAR (massimo 100 MB) e i permessi della cartella di destinazione.\n')
    print(json.dumps(result, ensure_ascii=False))
