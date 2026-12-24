"""Polls Deedbox for everything the entities show."""

from collections.abc import Awaitable
from dataclasses import replace

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .analytics import DeedboxAnalytics
from .api import (
    DeedboxAuthError,
    DeedboxClient,
    DeedboxData,
    DeedboxError,
    DeedboxForbiddenError,
    DeedboxRateLimitError,
    DeedboxResponseError,
    DeedboxTaskChangedError,
)
from .const import DOMAIN, LOGGER, UPDATE_INTERVAL

type DeedboxConfigEntry = ConfigEntry[DeedboxCoordinator]


def _error_key(err: DeedboxError) -> str:
    if isinstance(err, DeedboxAuthError):
        return "invalid_auth"
    if isinstance(err, DeedboxForbiddenError):
        return "forbidden"
    if isinstance(err, DeedboxResponseError):
        return "invalid_response"
    if isinstance(err, DeedboxTaskChangedError):
        return "task_changed"
    return "cannot_connect"


class DeedboxCoordinator(DataUpdateCoordinator[DeedboxData]):
    """Fetches one household's summary and tasks."""

    config_entry: DeedboxConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: DeedboxConfigEntry, version: str
    ) -> None:
        """Set up polling."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
            always_update=False,
        )
        self._analytics = DeedboxAnalytics(hass, entry, version)
        self.client = DeedboxClient(
            async_get_clientsession(hass), entry.data[CONF_TOKEN]
        )

    async def _async_update_data(self) -> DeedboxData:
        try:
            return await self.client.get_data()
        except DeedboxAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key=_error_key(err)
            ) from err
        except DeedboxError as err:
            # A 403 lands here too: a token paused by a plan change works again after an
            # upgrade, so it needs waiting out rather than replacing.
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key=_error_key(err),
                retry_after=(
                    err.retry_after if isinstance(err, DeedboxRateLimitError) else None
                ),
            ) from err

    def track(self, event: str) -> None:
        """Count an event, for people who left anonymous usage on."""
        self._analytics.track(event, self.data.summary)

    async def async_complete_task(
        self, task_id: str, due_on: str | None, completed_by: str | None
    ) -> None:
        """Mark a task done and take it off the list."""
        await self._async_send(self.client.complete_task(task_id, due_on, completed_by))
        self.track("task_completed")

        # Off the list at once; the refresh brings back whatever is next.
        self.async_set_updated_data(
            replace(
                self.data,
                tasks=[task for task in self.data.tasks if task["id"] != task_id],
            )
        )
        await self.async_request_refresh()

    async def async_record_usage(self, task_id: str, amount: float) -> None:
        """Send a usage reading."""
        await self._async_send(self.client.record_usage(task_id, amount))
        self.track("usage_recorded")
        await self.async_request_refresh()

    async def _async_send(self, request: Awaitable[None]) -> None:
        try:
            await request
        except DeedboxError as err:
            if isinstance(err, DeedboxAuthError):
                self.config_entry.async_start_reauth(self.hass)
            elif isinstance(err, DeedboxTaskChangedError):
                await self.async_request_refresh()
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key=_error_key(err)
            ) from err
