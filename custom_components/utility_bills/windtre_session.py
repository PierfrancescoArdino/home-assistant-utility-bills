"""Per-account WINDTRE OAuth renewal. Storage callbacks must be private and atomic."""
import asyncio
from time import time

import aiohttp


TOKEN_URL = "https://apigw.windtre.it/oauth2/token"
HEADERS = {
    "X-W3-hybrid-client": "web", "X-Stack": "LEGACY", "X-Wind-Client": "web",
    "X-Wind-Version": "pwa-5.1.0", "X-W3-hybrid-clientVersion": "pwa-5.1.0",
    "X-Language": "it", "X-Brand": "ONEBRAND", "X-Apgw": "apgw-v1",
    "Referer": "https://ac.windtre.it/", "Accept": "application/json",
}


class AuthorizationRequired(Exception):
    """Stop using a grant that was rejected or might have been consumed."""


class ServiceUnavailable(Exception):
    """Transport failed before sending the request."""


def valid(value):
    return isinstance(value, str) and 0 < len(value) <= 16384 and value.isascii() and all(
        32 < ord(c) < 127 for c in value)


async def exchange(refresh_token):
    """A single POST to the fixed gateway. No cookies, redirects or retries."""
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25),
                                     cookie_jar=aiohttp.DummyCookieJar()) as client:
        async with client.post(TOKEN_URL, headers=HEADERS, allow_redirects=False,
                               data={"grant_type": "refresh_token", "refresh_token": refresh_token}) as response:
            if response.status == 429:
                raise ServiceUnavailable("rate_limited")
            if response.status != 200:
                raise AuthorizationRequired("renewal_rejected")
            return await response.json()


class Session:
    """Share one instance per account across supplies and all scheduled operations."""

    def __init__(self, load, save):
        self.load = load
        self.save = save
        self.lock = asyncio.Lock()

    async def access(self):
        token, _ = await self.access_with_source()
        return token

    async def access_with_source(self):
        """Return the token and its provenance together under the same lock."""
        async with self.lock:
            state = await self.load() or {}
            now = time()
            if (valid(state.get("access_token")) and type(state.get("expires_at")) in (float, int)
                    and now + 90 < state["expires_at"] <= now + 86400):
                return state["access_token"], "cached"
            previous = state.get("refresh_token")
            if not valid(previous):
                raise AuthorizationRequired("renewal_unconfirmed" if state.get("renewal_pending") else "authorization_missing")
            # Leave a marker across cancellations, power loss or a lost response.
            # Do not silently replay a possibly rotated refresh token.
            await self.save({"renewal_pending": True})
            try:
                reply = await exchange(previous)
            except AuthorizationRequired:
                raise
            except ServiceUnavailable:
                await self.save(state)
                raise
            except aiohttp.ClientConnectorError:
                await self.save(state)
                raise ServiceUnavailable("connection_failed") from None
            except Exception:
                raise AuthorizationRequired("renewal_unconfirmed") from None
            if (not isinstance(reply, dict) or reply.get("error")
                    or not valid(reply.get("access_token")) or not valid(reply.get("refresh_token"))
                    or reply["refresh_token"] == previous
                    or str(reply.get("token_type")).lower() != "bearer"
                    or type(reply.get("expires_in")) is not int or not 90 < reply["expires_in"] <= 86400):
                raise AuthorizationRequired("unexpected_response")
            updated = {"access_token": reply["access_token"], "refresh_token": reply["refresh_token"],
                       "expires_at": now + reply["expires_in"], "last_renewal": now}
            await self.save(updated)
            return updated["access_token"], "refreshed"
