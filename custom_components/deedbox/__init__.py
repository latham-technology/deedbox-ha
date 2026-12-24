"""The Deedbox integration."""

from datetime import datetime

import probatio

from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, service
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .const import ANALYTICS_INTERVAL, ATTR_AMOUNT, DOMAIN, SERVICE_RECORD_USAGE
from .coordinator import DeedboxConfigEntry, DeedboxCoordinator

PLATFORMS = [Platform.SENSOR, Platform.TODO]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration's action."""
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_RECORD_USAGE,
        entity_domain=SENSOR_DOMAIN,
        schema={
            probatio.Required(ATTR_AMOUNT): probatio.All(
                probatio.Coerce(float), probatio.Range(min=0, max=100000)
            )
        },
        func="async_record_usage",
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: DeedboxConfigEntry) -> bool:
    """Set up a household."""
    integration = await async_get_integration(hass, DOMAIN)
    coordinator = DeedboxCoordinator(hass, entry, str(integration.version))
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    @callback
    def report_active(_now: datetime | None = None) -> None:
        coordinator.track("active")

    report_active()
    entry.async_on_unload(
        async_track_time_interval(hass, report_active, ANALYTICS_INTERVAL)
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: DeedboxConfigEntry) -> bool:
    """Unload a household."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
