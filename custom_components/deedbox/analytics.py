"""Anonymous usage counts, for people who left them on.

Deedbox says where they go, in the summary, so that can change without a release.
"""

from typing import Any
from uuid import uuid4

from aiohttp import ClientError, ClientTimeout

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_ANALYTICS, CONF_ANALYTICS_ID, LOGGER

TIMEOUT = ClientTimeout(total=10)


def analytics_options(enabled: bool) -> dict[str, Any]:
    """Return the options for a choice. The random id only counts installs, and goes when it's off."""
    if not enabled:
        return {CONF_ANALYTICS: False}
    return {CONF_ANALYTICS: True, CONF_ANALYTICS_ID: uuid4().hex}


class DeedboxAnalytics:
    """Sends events to Umami. Failures are ignored: nothing here may get in the way."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, version: str) -> None:
        """Set up reporting."""
        self._hass = hass
        self._entry = entry
        self._version = version

    def track(self, event: str, summary: dict[str, Any]) -> None:
        """Report an event in the background, if that's on and Deedbox says where."""
        # Off for connections made before there was a choice, until it's turned on.
        if not self._entry.options.get(CONF_ANALYTICS, False):
            return
        target = summary.get("analytics")
        if not isinstance(target, dict):
            return
        url, website = target.get("url"), target.get("website_id")
        if not isinstance(url, str) or not isinstance(website, str):
            return

        self._entry.async_create_background_task(
            self._hass, self._send(url, website, event), f"deedbox analytics {event}"
        )

    async def _send(self, url: str, website: str, event: str) -> None:
        payload = {
            "website": website,
            "hostname": "home-assistant",
            "url": f"/{event}",
            "name": event,
            "id": self._entry.options.get(CONF_ANALYTICS_ID),
            "data": {
                "integration_version": self._version,
                "home_assistant_version": HA_VERSION,
            },
        }
        try:
            async with async_get_clientsession(self._hass).post(
                f"{url.rstrip('/')}/api/send",
                json={"type": "event", "payload": payload},
                # Umami drops Home Assistant's own user agent as a bot.
                headers={
                    "User-Agent": f"Deedbox/{self._version} HomeAssistant/{HA_VERSION}"
                },
                timeout=TIMEOUT,
                allow_redirects=False,
            ) as response:
                if response.status >= 400:
                    LOGGER.debug("Analytics answered HTTP %s", response.status)
        except (ClientError, TimeoutError, ValueError) as err:
            LOGGER.debug("Couldn't send analytics: %s", err)
