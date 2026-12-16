"""One-shot diagnostic for the account owner's manually obtained access token.

Do not use another person's credentials. No login, refresh, cookie import,
browser impersonation, redirects, retries, or token persistence.
Stop if the server refuses access. A successful response is not evidence
that the provider supports third-party applications.
"""
from __future__ import annotations

import asyncio
from getpass import getpass, GetPassWarning
import json
import re
import sys
import warnings

from edison import project_observed_lists
from edison_oauth import json_request, OAuthError

RESOURCES = (
    ("contracts", "https://www.edisonenergia.it/api-b2c/contratti/v1/recuperoLista"),
    ("bills", "https://www.edisonenergia.it/api-b2c/epayment/v1/bills?tipologia=PAGATE_RECENTEMENTE"),
)


async def probe(session, token):
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token) or len(token) > 16384:
        raise ValueError("invalid_access_token_format")
    reports = []
    for expected, url in RESOURCES:
        try:
            payload = await json_request(session, "GET", url, headers={
                "Authorization": "Bearer " + token, "Accept": "application/json",
            })
        except OAuthError as exc:
            # Only known, non-sensitive classifications leave the process.
            reason = str(exc)
            report = {"resource": expected, "state": "rejected",
                      "reason": reason if re.fullmatch(r"http_[0-9]{3}", reason) else "request_failed"}
            reports.append(report)
            break
        lists = [item for name, item in project_observed_lists(payload, url) if name == expected]
        if not lists:
            reports.append({"resource": expected, "state": "unexpected_response"})
            break
        reports.append({"resource": expected, "state": "ok",
                        "rows": sum(len(item["contratti" if expected == "contracts" else "bollette"])
                                    for item in lists)})
    return {"state": "ok" if len(reports) == len(RESOURCES) and all(r["state"] == "ok" for r in reports)
            else "stopped", "resources": reports}


async def run(token):
    import aiohttp
    async with aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=20), trust_env=False,
        cookie_jar=aiohttp.DummyCookieJar(),
    ) as session:
        return await probe(session, token)


def main():
    if not sys.stdin.isatty():
        print(json.dumps({"state": "error", "reason": "interactive_terminal_required"}))
        return 1
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            token = getpass("Access token della tua sessione (input nascosto): ").strip()
        result = asyncio.run(run(token))
    except (KeyboardInterrupt, EOFError):
        result = {"state": "interrupted"}
    except Exception as exc:
        # Never emit exceptions, request URLs, response bodies or tokens.
        result = {"state": "error", "reason": type(exc).__name__}
    print(json.dumps(result, indent=2))
    return 0 if result["state"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
