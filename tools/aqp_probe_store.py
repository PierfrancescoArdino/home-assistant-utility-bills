"""Single-use encrypted local state for the optional MyAQP diagnostic.

Never use this as a production credential store or transfer it to another host.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import stat
import time

MAGIC = b"AQP-PROBE-1\x00"
LIMIT = 256_000
MAX_AGE = 7200


def _cipher(passphrase, salt):
    from cryptography.fernet import Fernet
    if not isinstance(passphrase, str) or len(passphrase) < 12:
        raise ValueError("Invalid local passphrase")
    key = hashlib.scrypt(passphrase.encode(), salt=salt, n=32768, r=8, p=1,
                         dklen=32, maxmem=64 * 1024 * 1024)
    return Fernet(base64.urlsafe_b64encode(key))


def seal(state, passphrase):
    raw = json.dumps(state, separators=(",", ":"), allow_nan=False).encode()
    if len(raw) > LIMIT // 2:
        raise ValueError("State too large")
    salt = os.urandom(16)
    return MAGIC + salt + _cipher(passphrase, salt).encrypt(raw)


def unseal(blob, passphrase):
    if len(blob) > LIMIT or not blob.startswith(MAGIC):
        raise ValueError("Invalid encrypted state")
    from cryptography.fernet import InvalidToken
    start = len(MAGIC)
    try:
        raw = _cipher(passphrase, blob[start:start+16]).decrypt(blob[start+16:], ttl=MAX_AGE)
        state = json.loads(raw)
    except (InvalidToken, ValueError, RecursionError):
        raise ValueError("Invalid or expired encrypted state") from None
    if not isinstance(state, dict) or type(state.get("expires")) not in (int, float):
        raise ValueError("Invalid state")
    now = time.time()
    if not now < state["expires"] <= now + MAX_AGE:
        raise ValueError("Expired state")
    return state


def state_path(path):
    path = Path(path).expanduser().absolute()
    parent = path.parent.resolve(strict=True)
    home = Path.home().resolve()
    repo = Path(__file__).resolve().parents[1]
    if not parent.is_relative_to(home) or parent.is_relative_to(repo):
        raise ValueError("Choose a local path in home outside the repository")
    return parent / path.name


def save(path, state, passphrase):
    path = state_path(path)
    blob = seal(state, passphrase)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(blob)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def consume(path, passphrase):
    path = state_path(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                or info.st_size > LIMIT):
            raise ValueError("Invalid state file permissions")
        state = unseal(stream.read(LIMIT + 1), passphrase)
        current = path.lstat()
        if (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino):
            raise ValueError("State file changed")
        # One-shot diagnostic. Do not retain the secret on disk after opening.
        path.unlink()
    return state
