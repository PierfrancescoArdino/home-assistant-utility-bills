"""Read only the configured mailbox folder using IMAP over TLS."""
import imaplib
import ssl
from contextlib import contextmanager
from datetime import date


@contextmanager
def connect(config):
    client = imaplib.IMAP4_SSL(config.get('host','imap.gmail.com'), config.get('port',993), ssl_context=ssl.create_default_context(), timeout=30)
    try:
        password = config['password']
        if config.get('gmail_app_password', config.get('host','imap.gmail.com')=='imap.gmail.com'):
            password = password.replace(' ', '')
        client.login(config['email'], password)
        folder = config['folder']
        if not folder.isascii() or any(c in folder for c in '\r\n"\\'):
            raise ValueError('Use an ASCII label without quotes or backslashes')
        status, _ = client.select('"'+folder+'"', readonly=True)
        if status != 'OK':
            raise ValueError('Cannot open label')
        yield client
    finally:
        try:
            client.logout()
        except (OSError, imaplib.IMAP4.error):
            pass


def validate(config):
    with connect(config):
        pass


def fetch(config, seen, batch_size=25):
    """Return a bounded batch of unseen UID/UIDVALIDITY pairs; never mark read."""
    with connect(config) as client:
        _, validity = client.response('UIDVALIDITY')
        if not validity or validity[0] is None:
            raise ValueError('Missing UIDVALIDITY')
        prefix = validity[0].decode('ascii') + ':'
        start = date.fromisoformat(config['start_date'])
        month = ('Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec')[start.month-1]
        since = f'{start.day:02d}-{month}-{start.year}'
        status, data = client.uid('SEARCH', None, 'SINCE', since)
        if status != 'OK':
            raise OSError('IMAP search failed')
        candidates = [u for u in data[0].split() if prefix+u.decode('ascii') not in seen]
        results = []
        for uid in candidates[:batch_size]:
            key = prefix+uid.decode('ascii')
            status, data = client.uid('FETCH', uid, '(RFC822.SIZE)')
            if status != 'OK':
                raise OSError('IMAP size fetch failed')
            import re
            size = re.search(rb'RFC822.SIZE (\d+)', b' '.join(x for x in data if isinstance(x, bytes)))
            if not size or int(size[1]) > 22_000_000:
                results.append((key, None)); continue
            status, data = client.uid('FETCH', uid, '(BODY.PEEK[])')
            if status != 'OK':
                raise OSError('IMAP message fetch failed')
            raw = next((x[1] for x in data if isinstance(x, tuple)), None)
            if raw is None:
                raise OSError('IMAP returned no message')
            results.append((key, raw))
        return results
