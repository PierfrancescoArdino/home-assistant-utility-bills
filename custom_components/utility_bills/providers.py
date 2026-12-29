"""Source adapters for the common ledger. Each scan owns its client and diagnostics."""
import asyncio
import re


def is_windtre(sid):
    return bool(re.fullmatch(r"windtre_native(?:_[a-f0-9]{32})?", sid))


def defer_bulk_check(sid, health):
    """Respect the daily interval after a protection redirect, including pre-RC6 scans."""
    if not is_windtre(sid) or health.get("state") != "error":
        return False
    steps = (health.get("last_scan") or {}).get("gateway") or []
    return health.get("sync_reason") == "portal_protected" or any(
        isinstance(step, dict) and step.get("redirect") == "other_host"
        and step.get("dns_suffix") == "perfdrive.com" for step in steps
    )


from dataclasses import dataclass

from . import intake, portals
from .registry import get_seen


@dataclass
class Scan:
    state: str
    auth_reason: str | None
    sync_reason: str
    stats: dict | None
    last_renewal: str | None = None


WIND_AUTH = frozenset({
    "authorization_missing", "renewal_rejected", "renewal_unconfirmed", "unexpected_response",
    "account_mismatch", "account_denied", "handoff_denied", "invalid_handoff",
    "unexpected_redirect", "session_missing", "energy_denied", "selection_changed",
})


def previous_wind_failure(secret):
    """Classify legacy errors from local flags only. Never retry a pending grant."""
    if not secret or not secret.get("authorization"):
        return "credentials_missing"
    grant = secret.get("oauth") or {}
    if grant.get("renewal_pending"):
        return "renewal_unconfirmed"
    if not grant.get("refresh_token"):
        return "authorization_missing"
    return "stage_unknown"


async def scan_windtre(self, sid, source):
    from homeassistant.util import dt as dt_util
    from .windtre_portal import sync, billing
    from .windtre_renewal import renew, oauth
    stats = {}
    store = self.windtre_store(sid)
    try:
        secret = await store.async_load()
        if not secret or not secret.get("authorization"):
            return Scan("auth_required", "credentials_missing", "", stats)
        async with asyncio.timeout(240):
            try:
                await sync(self, source, secret, dt_util.now().date(), stats, sid=sid)
            except billing.BillingError as exc:
                if str(exc) != "authorization_required" or not secret.get("oauth"):
                    raise
                # portals.pull resets the counters on the second scan. Keep the
                # sanitized renewal trace separate, including on an exception.
                trace = []
                try:
                    secret = await renew(store, secret, diagnostics=trace)
                    await sync(self, source, secret, dt_util.now().date(), stats, sid=sid)
                finally:
                    if trace:
                        stats["gateway"] = trace
    except oauth.AuthorizationRequired as exc:
        reason = str(exc)
        return Scan("auth_required", reason if reason in WIND_AUTH else "stage_unknown", "", stats)
    except oauth.ServiceUnavailable as exc:
        reason = str(exc) if str(exc) in {
            "rate_limited", "gateway_failed", "portal_protected", "energy_unavailable",
            "connection_failed", "response_too_large",
        } else "renewal_unavailable"
        return Scan("error", None, reason, stats)
    except billing.BillingError as exc:
        if str(exc) == "authorization_required":
            if not secret.get("oauth"):
                await store.async_remove()
                return Scan("auth_required", "authorization_missing", "", stats)
            return Scan("auth_required", "post_renewal_denied", "", stats)
        return Scan("error", None, str(exc), stats)
    except portals.DocumentUnavailable:
        return Scan("error", None, "pdf_unavailable", stats)
    except Exception:
        return Scan("error", None, "sync_failed", stats)
    return Scan("ok", None, "", stats, secret.get("last_renewal"))


async def scan_aqp(self, sid, source):
    state = "ok"
    auth_reason = None
    sync_reason = "storage"
    scan_stats = {}
    try:
        state = await self._poll_native(source, stats=scan_stats, sid=sid)
    except Exception as exc:
        from .aqp_native import sync_failure
        sync_reason = sync_failure(exc, scan_stats)
        state = "error"
    return Scan(state, auth_reason, sync_reason, scan_stats)


async def scan_bridge(self, sid, source):
    state = "ok"
    auth_reason = None
    sync_reason = "storage"
    scan_stats = None
    try:
        state = await self._poll_aqp_http(sid, source)
    except Exception:
        state = "error"
    return Scan(state, auth_reason, sync_reason, scan_stats)


async def scan_portal(self, sid, source):
    state = "ok"
    auth_reason = None
    sync_reason = "storage"
    scan_stats = {} if source.get("provider") == "edison" and "selected" in source else None
    client = self.portal_clients.get(sid)
    if source.get("provider") == "edison" and "selected" in source:
        try:
            client = await self._edison_client(sid, source)
        except Exception:
            state = "error"
    if client is None:
        if state != "error":
            state = "auth_required"
    else:
        try:
            async with asyncio.timeout(120):
                if source.get("provider") == "aqp":
                    from .supplies import find_supply
                    linked = {find_supply(self.db["supplies"], dict(
                        provider="aqp", utility="water", contract_id=contract))
                        for contract in client.selected}
                    if not linked or None in linked or linked != set(source.get("selected", [])):
                        raise ValueError("MyAQP selection changed")
                async for uid, record, pdf in portals.pull(
                        client, get_seen(self.db, sid), isolate_invalid=True,
                        **({"stats": scan_stats} if scan_stats is not None else {})):
                    await self._receive(sid, source, uid, record, pdf)
        except portals.ReauthenticationRequired as exc:
            if source.get("provider") == "edison" and "selected" in source:
                from .edison_portal import EdisonAuthError
                auth_reason = exc.reason if isinstance(exc, EdisonAuthError) else "access_denied"
                if not client.secret.get("refresh_token") or client.renewed:
                    await self.edison_store(sid).async_remove()
            self.portal_clients.pop(sid, None)
            if source.get("provider") == "aqp":
                await client.access.close()
            state = "auth_required"
        except Exception as exc:
            if source.get("provider") == "edison":
                from .edison_portal import sync_failure
                sync_reason = sync_failure(client, exc)
                if (isinstance(exc, portals.DocumentUnavailable) and exc.status == 404 and scan_stats
                        and set(scan_stats.get("pdf_http_errors", {})) == {"404"}
                        and not scan_stats.get("validation_errors")):
                    scan_stats["pdf_missing"] = scan_stats["pdf_http_errors"]["404"]
                    return Scan("ok", None, "", scan_stats, client.secret.get("last_renewal"))
            # Never log provider responses or signed URLs.
            state = "error"
    return Scan(state, auth_reason, sync_reason, scan_stats,
                client.secret.get("last_renewal") if client and source.get("provider") == "edison" and "selected" in source else None)


async def scan_mail(self, sid, source):
    state = "ok"
    auth_reason = None
    sync_reason = "storage"
    scan_stats = None
    try:
        messages = await self.hass.async_add_executor_job(
            intake.read_source, source, get_seen(self.db, sid), self.inbox, True)
    except Exception:
        messages = []
        state = "error"
    for uid, raw, *names in messages:
        try:
            record, pdf = await self.hass.async_add_executor_job(intake.decode, source, raw)
            if names:
                from .drive import original_filename
                if original_filename(names[0]):
                    record['original_filename'] = original_filename(names[0])
        except Exception:
            record = None
            pdf = await self.hass.async_add_executor_job(intake.candidate_pdf, source, raw)
        await self._receive(sid, source, uid, record, pdf)
    if state == "ok" and source.get("kind") == "myaqp":
        state = await self.hass.async_add_executor_job(intake.portal_health, self.inbox)
    return Scan(state, auth_reason, sync_reason, scan_stats)


ADAPTERS = {
    "aqp_http": scan_bridge,
    "portal": scan_portal,
    "imap": scan_mail,
    "folder": scan_mail,
    "myaqp": scan_mail,
}
PORTALS = {"edison": scan_portal, "aqp": scan_aqp}


def adapter(sid, source):
    kind = source.get("kind", "imap")
    if kind == "portal":
        provider = source.get("provider")
        if provider == "windtre" and is_windtre(sid):
            return scan_windtre
        if provider == "aqp" and not is_native(sid):
            return scan_portal
        return PORTALS.get(provider, scan_portal)
    return ADAPTERS[kind]


def is_native(sid):
    return sid == "aqp_native" or sid.startswith("aqp_native_")
