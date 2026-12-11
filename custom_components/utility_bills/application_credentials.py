"""Google OAuth registration for the optional Drive destination."""
from aiohttp import ClientResponseError
from homeassistant.components.application_credentials import AuthorizationServer
from homeassistant.helpers.config_entry_oauth2_flow import OAuth2Session


class DriveSession(OAuth2Session):
    """Open HA's reauthentication flow when Google rejects the user's grant."""

    async def async_ensure_token_valid(self):
        try:
            await super().async_ensure_token_valid()
        except ClientResponseError as exc:
            if exc.status in (400, 401):
                self.config_entry.async_start_reauth(self.hass)
            raise

    async def async_request(self, method, url, **kwargs):
        response = await super().async_request(method, url, **kwargs)
        if response.status == 401:
            self.config_entry.async_start_reauth(self.hass)
        return response


async def async_get_authorization_server(hass):
    return AuthorizationServer(authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
                               token_url="https://oauth2.googleapis.com/token")
