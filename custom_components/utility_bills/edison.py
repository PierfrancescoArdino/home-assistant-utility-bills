"""Read-only Edison connection test. Never persist credentials or responses."""
import asyncio
import json
import re

import aiohttp

ROOT = "https://www.edisonenergia.it/api-b2c/"
LISTS = (
    ("contratti", "contratti/v1/recuperoLista"),
    ("bollette", "epayment/v1/bills?tipologia=PAGATE_RECENTEMENTE"),
)


async def check_access(token):
    """Return only counts and safe error categories to the options flow."""
    if len(token) > 16384 or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token):
        return "edison_auth", {}
    counts = {}
    try:
        async with asyncio.timeout(25), aiohttp.ClientSession(
            cookie_jar=aiohttp.DummyCookieJar()
        ) as session:
            for key, path in LISTS:
                async with session.get(
                    ROOT + path, allow_redirects=False,
                    headers={"Authorization": "Bearer " + token, "Accept": "application/json"},
                ) as response:
                    if response.status in (401, 403):
                        return "edison_auth", {}
                    if response.status != 200:
                        return "edison_failed", {}
                    raw = bytearray()
                    async for chunk in response.content.iter_chunked(65536):
                        raw.extend(chunk)
                        if len(raw) > 4_000_000:
                            return "edison_shape", {}
                payload = json.loads(raw)
                if not isinstance(payload, dict):
                    return "edison_shape", {}
                header = payload.get("_header", {})
                if not isinstance(header, dict) or header.get("stato", 0) != 0:
                    return "edison_shape", {}
                rows = next((v for k, v in payload.items() if k.lower() == key), None)
                if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                    return "edison_shape", {}
                counts[key] = str(len(rows))
    except (aiohttp.ClientError, TimeoutError, OSError):
        return "edison_failed", {}
    except (ValueError, RecursionError):
        return "edison_shape", {}
    return None, counts
